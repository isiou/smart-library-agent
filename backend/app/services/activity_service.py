"""活动中心服务。

## 三种来源，一张表

`manual` / `wechat_import` / `wechat_sync` 写的是同一张 `activities` 表，
所以页面上的展示、筛选、排序完全一致 —— 来源只影响字段的**初始填充**。

## 抓取来的活动一律入草稿

从公众号正文里抽「活动时间 / 地点」是尽力而为的正则匹配，会有抽错的时候。
如果直接以 `published` 入库，一个抽错的日期就会直接展示给学生。
所以：**手动录入默认发布，抓取导入默认草稿**（`status='draft'`），
管理员在页面上核对后一键发布。宁可多一步，也不要让未经核对的时间地点见人。

没有用 LLM 做抽取，是因为批量导入 20 条链接就是 20 次计费调用，
而这些字段（时间、地点、主办）恰好是正则能覆盖的规整格式 ——
抽不到就留空并标记「待核对」，比花钱猜一个数字更诚实。
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Activity, User
from app.services.wechat import WechatProviderError, get_provider


logger = logging.getLogger(__name__)

KINDS = ("讲座", "展览", "读书会", "培训", "竞赛", "其他")
SOURCE_MANUAL = "manual"
SOURCE_WECHAT_IMPORT = "wechat_import"
SOURCE_WECHAT_SYNC = "wechat_sync"
STATUSES = ("draft", "published", "cancelled")

# 一次最多导入多少条链接。管理员误粘一整个文件时不至于把服务打满。
MAX_IMPORT_URLS = 50


# ============================================================
# 从正文里尽力抽取结构化字段
# ============================================================

# 2025年3月15日 / 2025-03-15 / 2025/3/15 / 3月15日
_DATE_PATTERNS = [
    re.compile(r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?"),
    re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
]
# 19:00 / 19：00 / 晚上7点 / 下午3点半
_TIME_PATTERNS = [
    re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})"),
    re.compile(r"(上午|下午|晚上|中午|早上)?\s*(\d{1,2})\s*[点時时](?:(\d{1,2})分?|半)?"),
]
# 交替**必须长选项在前**：正则交替是首次匹配优先。把 `主\s*办` 放在 `主办单位` 前面时，
# `主办单位：历史学院` 会让 `主办` 先匹配掉，捕获组拿到 `单位：历史学院` —— 实测踩到。
# 同理 `地\s*点` 不能排在 `活动地点` 前面。
_LOCATION = re.compile(r"(?:活动地点|举办地点|活动地址|地\s*点|地\s*址)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_ORGANIZER = re.compile(r"(?:主办单位|承办单位|组织单位|主办方|主\s*办)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_RANGE = re.compile(
    r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?\s*[-—~至到]\s*"
    r"(?:(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*)?(\d{1,2})\s*日?"
)


def _year_from(text: str, fallback: int) -> int:
    m = re.search(r"(20\d{2})\s*年", text)
    return int(m.group(1)) if m else fallback


def parse_datetime_hint(text: str, *, today: datetime | None = None) -> datetime | None:
    """尽力抽取第一个看起来像活动时间的日期时间。

    匹配不上时返回 ``None`` 而不猜一个：空字段管理员还能补，错的日期不能 —— 它会以
    「确定」的样子送到学生面前。
    """
    if not text:
        return None
    now = today or datetime.now(UTC)
    head = text[:2000]  # 日期几乎总在开头；限制长度避免正文里的历史日期抢先命中

    year, month, day = None, None, None
    m = _RANGE.search(head)
    if m:
        year = int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3))
    else:
        for pattern in _DATE_PATTERNS:
            m = pattern.search(head)
            if not m:
                continue
            groups = m.groups()
            if len(groups) == 3:
                year, month, day = int(groups[0]), int(groups[1]), int(groups[2])
            else:
                month, day = int(groups[0]), int(groups[1])
            break

    if month is None or day is None:
        return None
    if year is None:
        # 只写了「3月15日」时补年份：已过去就认为是明年。
        year = now.year
        with_year = _safe_dt(year, month, day)
        if with_year and with_year < now - timedelta(days=1):
            year += 1

    hour, minute = 0, 0
    for pattern in _TIME_PATTERNS:
        tm = pattern.search(head)
        if not tm:
            continue
        groups = tm.groups()
        if len(groups) == 2:
            hour, minute = int(groups[0]), int(groups[1])
        else:
            marker, h, mm = groups
            hour = int(h)
            if mm == "半" or tm.group(0).endswith("半"):
                minute = 30
            elif mm:
                minute = int(mm)
            if marker in ("下午", "晚上") and hour < 12:
                hour += 12
            elif marker == "中午" and hour < 12:
                hour = 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            break
        hour, minute = 0, 0

    return _safe_dt(year, month, day, hour, minute)


def _safe_dt(year: int, month: int, day: int, hour: int = 0, minute: int = 0):
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError:
        return None


def parse_location(text: str) -> str:
    m = _LOCATION.search(text or "")
    return m.group(1).strip() if m else ""


def parse_organizer(text: str) -> str:
    m = _ORGANIZER.search(text or "")
    return m.group(1).strip() if m else ""


def guess_kind(title: str, text: str = "") -> str:
    blob = f"{title or ''} {text or ''}"
    for kind, words in (
        ("讲座", ("讲座", "讲坛", "报告会", "沙龙", "论坛", "分享会")),
        ("展览", ("展览", "展出", "展陈", "特展")),
        ("读书会", ("读书会", "共读", "书友", "阅读分享")),
        ("培训", ("培训", "工作坊", "讲座培训", "实操", "课堂")),
        ("竞赛", ("竞赛", "比赛", "大赛", "挑战赛")),
    ):
        if any(w in blob for w in words):
            return kind
    return "其他"


def extract_activity_fields(article: dict, *, today: datetime | None = None) -> dict:
    """把抓取到的文章转成 Activity 字段 + 待核对字段清单。"""
    title = (article.get("title") or "").strip() or "未命名活动"
    content = article.get("content") or ""
    blob = f"{title}\n{content}"

    start = parse_datetime_hint(blob, today=today)
    location = parse_location(blob)
    organizer = parse_organizer(blob)

    # 抽不到的字段要显式告诉管理员，而不是静默留空。
    missing = []
    if start is None:
        missing.append("时间")
    if not location:
        missing.append("地点")
    if not organizer:
        missing.append("主办方")

    summary = re.sub(r"\s+", " ", content).strip()[:200]
    return {
        "title": title[:300],
        "summary": summary,
        "content": content,
        "start_at": start,
        "location": location[:200],
        "organizer": organizer[:200],
        "kind": guess_kind(title, content),
        "source_url": (article.get("url") or "")[:500],
        "cover_image_url": (article.get("cover_image_url") or "")[:500],
        "needs_review": missing,
    }


# ============================================================
# 查询
# ============================================================


def _apply_when(stmt, when: str, now: datetime):
    """upcoming / ongoing / past 三种筛选 —— 「最近的活动」靠它们成立。

    关于 `end_at` 为空：**不能当作「永远进行中」**。早先写成
    ``end_at IS NULL OR end_at >= now``，于是 2020 年那条没有结束时间的活动
    在 2025 年仍被判为 ongoing，同时又被判为 past —— 实测踩到。
    没有结束时间时按「当天结束」处理，这是唯一不会把陈年旧事说成正在进行的解释。
    """
    # 没有 end_at 时用 start_at 当天末尾兜底。
    effective_end = func.coalesce(Activity.end_at, func.datetime(Activity.start_at, "+1 day"))

    if when == "upcoming":
        return stmt.where(Activity.start_at.is_not(None), Activity.start_at >= now)
    if when == "ongoing":
        return stmt.where(
            Activity.start_at.is_not(None),
            Activity.start_at <= now,
            effective_end >= now,
        )
    if when == "past":
        # 与 ongoing 互补：用同一个 effective_end 判断，两者不会重叠。
        return stmt.where(
            Activity.start_at.is_not(None),
            effective_end < now,
        )
    return stmt


async def list_activities(
    session: AsyncSession,
    *,
    include_unpublished: bool = False,
    when: str = "",
    kind: str = "",
    q: str = "",
    page: int = 1,
    size: int = 20,
) -> tuple[list[Activity], int]:
    now = datetime.now(UTC)
    conditions = []
    if not include_unpublished:
        # 学生只看得到已发布。草稿与已取消都不出现。
        conditions.append(Activity.status == "published")
    if kind:
        conditions.append(Activity.kind == kind)
    if q:
        like = f"%{q}%"
        conditions.append(or_(Activity.title.like(like), Activity.summary.like(like)))

    count_stmt = select(func.count(Activity.id))
    list_stmt = select(Activity)
    for cond in conditions:
        count_stmt = count_stmt.where(cond)
        list_stmt = list_stmt.where(cond)

    list_stmt = _apply_when(list_stmt, when, now)
    count_stmt = _apply_when(count_stmt, when, now)

    total = (await session.execute(count_stmt)).scalar() or 0

    # 排序：即将开始的按时间正序（最近的在最前），往期按时间倒序（最新的在最前）。
    if when == "past":
        list_stmt = list_stmt.order_by(Activity.start_at.desc().nullslast(), Activity.id.desc())
    else:
        list_stmt = list_stmt.order_by(Activity.start_at.asc().nullslast(), Activity.id.desc())

    rows = (await session.execute(list_stmt.offset(max(page - 1, 0) * size).limit(size))).scalars().all()
    return list(rows), total


async def get_activity(session: AsyncSession, activity_id: int) -> Activity | None:
    return (await session.execute(select(Activity).where(Activity.id == activity_id))).scalar_one_or_none()


# ============================================================
# 写
# ============================================================


async def create_activity(session: AsyncSession, data: dict, *, user: User | None = None) -> Activity:
    payload = {k: v for k, v in data.items() if hasattr(Activity, k)}
    payload.setdefault("source", SOURCE_MANUAL)
    payload.setdefault("status", "published")
    if user is not None:
        payload["created_by"] = user.id
    activity = Activity(**payload)
    session.add(activity)
    await session.commit()
    await session.refresh(activity)
    return activity


async def update_activity(session: AsyncSession, activity: Activity, data: dict) -> Activity:
    """按 `data` 更新一条活动。

    **必须在这里校验时间顺序，schema 校验不到。** Pydantic 的 `end_after_start`
    只能看到本次请求载荷：只传 `end_at` 时它无法与**库里已有的** `start_at`
    比较。而「进行中 / 往期」两个筛选靠 `coalesce(end_at, start_at + 1 天)`
    划分，`end_at < start_at` 会让一条活动同时落进 upcoming 与 past、
    且永远不在 ongoing。
    """
    for key, value in data.items():
        if hasattr(Activity, key):
            setattr(activity, key, value)
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        raise ValueError("end_at 不能早于 start_at（时间顺序会在筛选里自相矛盾）")
    await session.commit()
    await session.refresh(activity)
    return activity


async def delete_activity(session: AsyncSession, activity: Activity) -> None:
    await session.delete(activity)
    await session.commit()


async def _existing_source_urls(session: AsyncSession, urls: list[str]) -> set[str]:
    """已导入过的 URL 集合，重跑同步不会产生重复行。"""
    if not urls:
        return set()
    rows = (
        (await session.execute(select(Activity.source_url).where(Activity.source_url.in_(urls))))
        .scalars()
        .all()
    )
    return {r for r in rows if r}


async def import_from_urls(
    session: AsyncSession,
    urls: list[str],
    *,
    user: User | None = None,
    kind: str = "",
) -> dict:
    """抓取一批公众号链接。

    默认入**草稿**：正文里的时间地点是正则抽的，会抽错，不该未经核对就给学生看。
    已经导入过的链接会跳过（按 `source_url` 去重），所以重复粘贴同一批不会产生重复行。
    """

    cleaned = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if len(cleaned) > MAX_IMPORT_URLS:
        cleaned = cleaned[:MAX_IMPORT_URLS]

    already = await _existing_source_urls(session, cleaned)
    imported: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []

    semaphore = asyncio.Semaphore(5)

    async def fetch_one(url: str) -> tuple[str, str | None, Exception | None]:
        async with semaphore:
            try:
                return url, await _scrape(url), None
            except Exception as exc:
                return url, None, exc

    to_fetch = [url for url in cleaned if url not in already]
    fetched = {
        url: (text, error)
        for url, text, error in await asyncio.gather(*(fetch_one(value) for value in to_fetch))
    }

    for url in cleaned:
        if url in already:
            skipped.append({"url": url, "reason": "已导入过"})
            continue
        text, error = fetched[url]
        if error is not None:
            logger.warning("Activity article fetch failed (%s)", type(error).__name__)
            failed.append({"url": url, "reason": "抓取失败，请检查链接或稍后重试"})
            continue
        if not text or not text.strip():
            failed.append({"url": url, "reason": "未取到正文"})
            continue

        article = {"title": _title_from(text, url), "content": text, "url": url}
        fields = extract_activity_fields(article)
        payload = {
            "title": fields["title"],
            "summary": fields["summary"],
            "content": fields["content"],
            # 原文与整理结果分开存：AI 改写会出错，没有原文就无法复核。
            "content_raw": text,
            # 待 AI 整理。导入是正则抽取的，整理后由模型重抽并回填校验。
            "refine_status": "pending",
            "start_at": fields["start_at"],
            "location": fields["location"],
            "organizer": fields["organizer"],
            "kind": kind or fields["kind"],
            "source": SOURCE_WECHAT_IMPORT,
            "source_url": url,
            "cover_image_url": fields["cover_image_url"],
            # 抓取到的内容一律先进审核队列当草稿：调用方不得在导入时就把机器抽取的
            # 活动信息发布出去。
            "status": "draft",
            "created_by": user.id if user else None,
        }
        activity = Activity(**payload)
        session.add(activity)
        await session.flush()
        imported.append(
            {
                "id": activity.id,
                "title": activity.title,
                "kind": activity.kind,
                "start_at": activity.start_at.isoformat() if activity.start_at else None,
                "location": activity.location,
                "needs_review": fields["needs_review"],
            }
        )

    await session.commit()
    return {
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
        "total": len(cleaned),
    }


async def _scrape(url: str) -> str:
    import asyncio

    from app.services.document_service import DocumentService

    return await asyncio.to_thread(DocumentService.scrape_wechat_url, url)


def _title_from(text: str, url: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if len(line) >= 4:
            return line[:120]
    return url


async def sync_from_wechat(
    session: AsyncSession,
    account: str = "",
    *,
    limit: int = 10,
    user: User | None = None,
) -> dict:
    """走 Provider 拉取。未配置凭据时抛 ``WechatProviderError``（由路由转成 503）。"""
    provider = get_provider()
    if not provider.is_configured():
        raise WechatProviderError(provider.configuration_hint())

    articles = await provider.fetch_articles(account, limit)
    urls = [a.url for a in articles if a.url]
    already = await _existing_source_urls(session, urls)

    imported: list[dict] = []
    skipped: list[dict] = []
    for article in articles:
        if not article.url:
            continue
        if article.url in already:
            skipped.append({"url": article.url, "reason": "已导入过"})
            continue
        fields = extract_activity_fields(
            {
                "title": article.title,
                "content": article.content,
                "url": article.url,
                "cover_image_url": article.cover_image_url,
            }
        )
        activity = Activity(
            title=fields["title"],
            summary=fields["summary"],
            content=fields["content"],
            content_raw=article.content or "",
            refine_status="pending",
            start_at=fields["start_at"],
            location=fields["location"],
            organizer=fields["organizer"],
            kind=fields["kind"],
            source=SOURCE_WECHAT_SYNC,
            source_url=article.url[:500],
            cover_image_url=fields["cover_image_url"][:500],
            # 与批量导入同一原则：抓取内容先入草稿。
            status="draft",
            created_by=user.id if user else None,
        )
        session.add(activity)
        await session.flush()
        imported.append(
            {
                "id": activity.id,
                "title": activity.title,
                "needs_review": fields["needs_review"],
            }
        )

    await session.commit()
    return {"imported": imported, "skipped": skipped, "failed": [], "total": len(articles)}


# ============================================================
# AI 整理
# ============================================================

# 需要 AI 给出原文依据的字段。
EVIDENCE_FIELDS = ("start_at", "end_at", "location", "organizer")

# 整理后需要写回 Activity 的字段。
# **location / organizer 必须在这里** —— 早先漏了这两个，于是 AI 抽出的地点与主办
# 通过了依据校验、却从未写回数据库（端到端验证脚本抓到的真实缺陷）。
_REFINED_TEXT_FIELDS = ("content", "summary", "kind", "location", "organizer")
_REFINED_TIME_FIELDS = ("start_at", "end_at")


def _normalise_for_match(text: str) -> str:
    """压掉所有空白，让依据片段能跨越硬换行匹配上。

    公众号正文常把一句话硬折成多行，而 AI 引用依据时会写成连续的一行。
    不做归一化的话，一个**正确**的依据会因为换行差异被判为「找不到」，
    于是所有字段都被标成不可靠 —— 保护机制反而失去了信号。
    """
    return re.sub(r"\s+", "", text or "")


def verify_evidence(parsed: dict, raw_text: str) -> dict[str, bool]:
    """检查每个字段引用的依据是否真的出现在原文里。

    返回 field -> 依据是否命中的映射。完全没有依据的字段也记 ``False``：「没有依据」和
    「依据是假的」对学生来说是同一件事 —— 都不该直接展示。

    这是一个**绊线，不是证明**。它挡住的是「AI 编了一个日期并顺手编了一句依据」——
    编造的依据几乎不可能逐字出现在原文里。它挡不住的是 AI 引用了一段真实存在、
    但被它理解错了的文字；那只能靠管理员核对。
    """
    haystack = _normalise_for_match(raw_text)
    result: dict[str, bool] = {}
    for field in EVIDENCE_FIELDS:
        evidence = _normalise_for_match(str(parsed.get(f"{field}_evidence") or ""))
        value = str(parsed.get(field) or "").strip()
        if not value:
            # 字段本来就没抽到，无所谓验不验证。
            result[field] = True
            continue
        result[field] = bool(evidence) and evidence in haystack
    return result


def _parse_ai_datetime(value) -> datetime | None:
    """只接受模型实际会产出的日期格式，其余一律拒绝。"""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def apply_refinement(activity: Activity, parsed: dict, *, provider: str = "") -> dict:
    """把模型输出写回活动，返回变更摘要。

    **原文永不丢弃**：第一次整理时把当前 `content` 存进 `content_raw`，
    此后整理只覆盖 `content`。整理会出错，没有原文就无法复核。
    """
    raw_source = activity.content_raw or activity.content or ""
    if not activity.content_raw:
        activity.content_raw = raw_source

    changed: list[str] = []

    for field in _REFINED_TEXT_FIELDS:
        value = parsed.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if not text or text == getattr(activity, field):
            continue
        setattr(activity, field, text)
        changed.append(field)

    # kind 必须是已知取值，模型偶尔会自创一个。
    if activity.kind not in KINDS:
        activity.kind = guess_kind(activity.title, activity.content or "")

    for field in _REFINED_TIME_FIELDS:
        value = _parse_ai_datetime(parsed.get(field))
        if value is None or value == getattr(activity, field):
            continue
        setattr(activity, field, value)
        changed.append(field)

    # AI 抽取的时间同样要过顺序检查：这条写入路径绕过所有 schema，
    # 一个抽错的结束时间会让活动同时出现在「即将开始」与「往期」里。
    # 清掉 end_at（而不是丢弃整条整理结果）—— 保留开始时间与其余字段。
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        logger.warning("refinement produced end_at < start_at for activity %s; clearing end_at", activity.id)
        activity.end_at = None
        if "end_at" in changed:
            changed.append("end_at->cleared")

    verified = verify_evidence(parsed, raw_source)
    unverified = [f for f, ok in verified.items() if not ok]
    # 被标记为不可靠的字段要清掉吗？不清 —— 清掉会丢掉可能正确的信息。
    # 但**必须降级为草稿**：一个追溯不到出处的字段不能未经人工核对就展示给学生。
    if unverified and activity.status == "published":
        activity.status = "draft"
        changed.append("status->draft")

    activity.field_evidence = {f: str(parsed.get(f"{f}_evidence") or "") for f in EVIDENCE_FIELDS}
    activity.field_verified = verified
    conf = parsed.get("confidence")
    activity.field_confidence = conf if isinstance(conf, dict) else {}
    activity.refine_notes = str(parsed.get("notes") or "")[:2000]
    activity.refine_provider = provider or ""
    activity.refine_status = "done"
    activity.refined_at = datetime.now(UTC)
    return {"changed": changed, "unverified": unverified}


async def refine_activity(session: AsyncSession, activity: Activity, *, provider: str = "") -> dict:
    """整理**一条**活动：重排正文 + 抽取字段 + 回填校验。

    阻塞式 LLM 调用通过 `asyncio.to_thread` 下放，与项目里其它 LLM 调用一致。
    """
    from app.services.document_service import DocumentService

    source = activity.content_raw or activity.content or ""
    if not source.strip():
        activity.refine_status = "skipped"
        activity.refine_notes = "没有可整理的正文"
        await session.commit()
        return {"status": "skipped", "reason": "没有可整理的正文"}

    activity.refine_status = "running"
    await session.commit()

    # 调用方通常传空字符串表示「用服务端配置的默认值」，`DocumentService` 内部才会
    # 把它解析成实际 provider。**在这里先解析一次**，否则记录下来的
    # `refine_provider` 是空字符串，前端会显示成「via 」后面什么都没有 ——
    # 真实数据上踩到过（两条活动的 refine_provider 都是 ''）。
    from app.services.document_service import normalize_refine_provider

    resolved_provider = normalize_refine_provider(provider or None)

    try:
        parsed = await asyncio.to_thread(DocumentService.refine_activity, source, resolved_provider)
    except Exception as exc:
        logger.warning("Activity %s refinement failed: %s", activity.id, exc)
        activity.refine_status = "failed"
        activity.refine_notes = f"整理失败：{exc}"[:2000]
        await session.commit()
        return {"status": "failed", "reason": str(exc)[:200]}

    if parsed.get("parse_failed"):
        activity.refine_status = "failed"
        activity.refine_notes = "模型返回的内容无法解析为结构化结果，已保留原文"
        await session.commit()
        return {"status": "failed", "reason": "无法解析模型输出"}

    summary = apply_refinement(activity, parsed, provider=resolved_provider)
    await session.commit()
    return {"status": "done", **summary}


async def refine_many(
    session_factory,
    activity_ids: list[int],
    *,
    provider: str = "",
    progress=None,
) -> dict:
    """批量整理。**每条一个独立 session**，一条失败不影响其余。

    PDF 导入的后台管线用的是同一种写法：长任务里不要把所有条目放在一个事务里，
    否则一条出错就整体回滚，而且会长时间持写锁。
    """
    done = failed = skipped = 0
    unverified_fields: list[str] = []

    for index, activity_id in enumerate(activity_ids, start=1):
        async with session_factory() as session:
            activity = await get_activity(session, activity_id)
            if activity is None:
                failed += 1
                continue
            result = await refine_activity(session, activity, provider=provider)
        state = result.get("status")
        if state == "done":
            done += 1
            unverified_fields.extend(result.get("unverified") or [])
        elif state == "skipped":
            skipped += 1
        else:
            failed += 1
        if progress is not None:
            progress(index, len(activity_ids), activity_id)

    return {
        "done": done,
        "failed": failed,
        "skipped": skipped,
        "total": len(activity_ids),
        # 汇总「哪些字段追溯不到出处」，让管理员一眼看到要重点核对什么。
        "unverified_fields": sorted(set(unverified_fields)),
    }


async def refine_pending(session_factory, *, limit: int = 50, provider: str = "", progress=None) -> dict:
    """整理所有处于 pending/failed 状态的活动。导入后的后台任务调它。"""
    async with session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(Activity.id)
                    .where(Activity.refine_status.in_(("pending", "failed")))
                    .order_by(Activity.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    if not rows:
        return {"done": 0, "failed": 0, "skipped": 0, "total": 0, "unverified_fields": []}
    return await refine_many(session_factory, list(rows), provider=provider, progress=progress)


async def schedule_refinement(activity_ids: list[int], *, provider: str = "") -> dict:
    """导入完成后在**后台**整理这批活动。

    为什么放后台：一张活动 8–20 秒，批量导入 20 条就是几分钟。同步等待会让
    HTTP 请求超时，而且管理员看不到任何进度。PDF 导入管线用的是同一套做法
    （`app.main.track_background_task`）。

    整理失败不回滚导入 —— 活动已经入库、原文仍在，管理员可以稍后手动重试。
    """
    from app.database.session import async_session
    from app.main import track_background_task

    async def _run() -> None:
        try:
            result = await refine_many(async_session, activity_ids, provider=provider)
            logger.info(
                "background activity refinement finished: done=%s failed=%s unverified=%s",
                result.get("done"),
                result.get("failed"),
                result.get("unverified_fields"),
            )
        except Exception:
            logger.exception("background activity refinement crashed")

    track_background_task(_run())
    return {"scheduled": len(activity_ids)}


async def activity_stats(session: AsyncSession) -> dict:
    """页头统计。学生视角与管理员视角用同一个接口，未发布的由路由决定是否计入。"""
    now = datetime.now(UTC)
    total = (await session.execute(select(func.count(Activity.id)))).scalar() or 0
    published = (
        await session.execute(select(func.count(Activity.id)).where(Activity.status == "published"))
    ).scalar() or 0
    upcoming = (
        await session.execute(
            select(func.count(Activity.id)).where(
                Activity.status == "published",
                Activity.start_at.is_not(None),
                Activity.start_at >= now,
            )
        )
    ).scalar() or 0
    drafts = (
        await session.execute(select(func.count(Activity.id)).where(Activity.status == "draft"))
    ).scalar() or 0
    by_source = (
        await session.execute(select(Activity.source, func.count(Activity.id)).group_by(Activity.source))
    ).all()
    return {
        "total": total,
        "published": published,
        "upcoming": upcoming,
        "drafts": drafts,
        "by_source": [{"source": s or "manual", "count": n} for s, n in by_source],
    }

"""活动中心服务：手动录入与公众号导入/同步共用一张表，抓取内容先入草稿，AI 整理在后台执行。"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Activity, User
from app.services.wechat import WechatProviderError, get_provider
from app.utils.datetimes import as_local_iso, now_local_naive
from app.utils.executors import run_llm
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)

KINDS = ("讲座", "展览", "读书会", "培训", "竞赛", "其他")
SOURCE_MANUAL = "manual"
SOURCE_WECHAT_IMPORT = "wechat_import"
SOURCE_WECHAT_SYNC = "wechat_sync"
STATUSES = ("draft", "published", "cancelled")

# 一次最多导入多少条链接。管理员误粘一整个文件时不至于把服务打满。
MAX_IMPORT_URLS = 50


# 从正文里尽力抽取结构化字段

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
# 正则交替长选项在前，避免 `主办` 抢先匹配 `主办单位`。
_LOCATION = re.compile(r"(?:活动地点|举办地点|活动地址|地\s*点|地\s*址)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_ORGANIZER = re.compile(r"(?:主办单位|承办单位|组织单位|主办方|主\s*办)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_RANGE = re.compile(
    r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?\s*[-—~至到]\s*"
    r"(?:(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*)?(\d{1,2})\s*日?"
)


def parse_datetime_hint(text: str, *, today: datetime | None = None) -> datetime | None:
    """尽力抽取正文里第一个像活动时间的日期时间，匹配不上返回 None。

    Args:
        text: 活动正文。
        today: 补年份的基准日期，默认当前时间。
    """
    if not text:
        return None
    now = today or now_local_naive()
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
    """构造 datetime，非法日期返回 None。"""
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError:
        return None


def parse_location(text: str) -> str:
    """从正文抽取活动地点，抽不到返回空串。"""
    m = _LOCATION.search(text or "")
    return m.group(1).strip() if m else ""


def parse_organizer(text: str) -> str:
    """从正文抽取主办方，抽不到返回空串。"""
    m = _ORGANIZER.search(text or "")
    return m.group(1).strip() if m else ""


def guess_kind(title: str, text: str = "") -> str:
    """按关键词把活动归入已知类型，未命中归为其他。"""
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


# 查询


def _apply_when(stmt, when: str, now: datetime):
    """施加 upcoming / ongoing / past 时间筛选，缺 `end_at` 按开始当天结束兜底。"""
    # 没有 end_at 时用 start_at 当天末尾（次日 00:00）兜底。
    effective_end = func.coalesce(Activity.end_at, func.datetime(func.date(Activity.start_at), "+1 day"))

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
    """分页查询活动，返回条目与总数。

    Args:
        include_unpublished: 是否含草稿与已取消，供管理端使用。
        when: 时间筛选，取 upcoming / ongoing / past。
    """
    # 活动时间是北京时间墙钟，筛选也必须用同一口径；用 UTC 会整体偏移 8 小时。
    now = now_local_naive()
    conditions = []
    if not include_unpublished:
        # 学生只看得到已发布。草稿与已取消都不出现。
        conditions.append(Activity.status == "published")
    if kind:
        conditions.append(Activity.kind == kind)
    if q:
        like = like_pattern(q)
        conditions.append(
            or_(
                Activity.title.like(like, escape="\\"),
                Activity.summary.like(like, escape="\\"),
            )
        )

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
    """按编号取单条活动。"""
    return (await session.execute(select(Activity).where(Activity.id == activity_id))).scalar_one_or_none()


# 写


async def create_activity(session: AsyncSession, data: dict, *, user: User | None = None) -> Activity:
    """创建活动，手动录入默认发布。"""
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
    """按 `data` 更新活动，并校验开始/结束时间顺序。"""
    for key, value in data.items():
        if hasattr(Activity, key):
            setattr(activity, key, value)
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        raise ValueError("end_at 不能早于 start_at（时间顺序会在筛选里自相矛盾）")
    await session.commit()
    await session.refresh(activity)
    return activity


async def delete_activity(session: AsyncSession, activity: Activity) -> None:
    """删除活动。"""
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
    """抓取一批公众号链接入草稿活动，按 `source_url` 去重。"""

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
            # 抓取内容一律先入草稿，调用方不得在导入时直接发布。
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
                "start_at": as_local_iso(activity.start_at),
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
    """在线程里抓取公众号正文。"""
    from app.services.document_service import DocumentService

    return await asyncio.to_thread(DocumentService.scrape_wechat_url, url)


def _title_from(text: str, url: str) -> str:
    """取正文首个非空行作标题，没有时退回 URL。"""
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
    """走 Provider 拉取。未配置凭据时抛 `WechatProviderError`（由路由转成 503）。"""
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
    return {
        "imported": imported,
        "skipped": skipped,
        "failed": [],
        "total": len(articles),
    }


# AI 整理

# 需要 AI 给出原文依据的字段。
EVIDENCE_FIELDS = ("start_at", "end_at", "location", "organizer")

# 整理后需要写回 Activity 的字段。
_REFINED_TEXT_FIELDS = ("content", "summary", "kind", "location", "organizer")
_REFINED_TIME_FIELDS = ("start_at", "end_at")


def _normalise_for_match(text: str) -> str:
    """压掉所有空白，让依据片段能跨越硬换行匹配。"""
    return re.sub(r"\s+", "", text or "")


def verify_evidence(parsed: dict, raw_text: str) -> dict[str, bool]:
    """检查每个字段引用的依据是否逐字出现在原文里。

    Returns:
        字段到依据是否命中的映射；无依据的字段也记 False。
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
    """把模型输出写回活动，首次整理保留原文，返回变更摘要。"""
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

    # 时间顺序矛盾时清掉 end_at，保留开始时间与其余字段。
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        logger.warning(
            "refinement produced end_at < start_at for activity %s; clearing end_at",
            activity.id,
        )
        activity.end_at = None
        if "end_at" in changed:
            changed.append("end_at->cleared")

    verified = verify_evidence(parsed, raw_source)
    unverified = [f for f, ok in verified.items() if not ok]
    # 依据不通过不清空值，但降级为草稿待人工核对。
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
    activity.refined_at = now_local_naive()
    return {"changed": changed, "unverified": unverified}


async def refine_activity(session: AsyncSession, activity: Activity, *, provider: str = "") -> dict:
    """整理一条活动：重排正文、抽取字段并回填校验。"""
    from app.services.document_service import DocumentService

    source = activity.content_raw or activity.content or ""
    if not source.strip():
        activity.refine_status = "skipped"
        activity.refine_notes = "没有可整理的正文"
        await session.commit()
        return {"status": "skipped", "reason": "没有可整理的正文"}

    activity.refine_status = "running"
    await session.commit()

    # 先解析默认 provider，避免把空字符串记进 `refine_provider`。
    from app.services.document_service import normalize_refine_provider

    resolved_provider = normalize_refine_provider(provider or None)

    try:
        parsed = await run_llm(DocumentService.refine_activity, source, resolved_provider, timeout=120)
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
    """批量整理，每条一个独立 session，一条失败不影响其余。"""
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
        return {
            "done": 0,
            "failed": 0,
            "skipped": 0,
            "total": 0,
            "unverified_fields": [],
        }
    return await refine_many(session_factory, list(rows), provider=provider, progress=progress)


async def schedule_refinement(activity_ids: list[int], *, provider: str = "") -> dict:
    """导入完成后在后台任务里整理这批活动，失败不回滚导入。"""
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
    """页头统计。学生视角与管理员视角用同一个端点，未发布的由路由决定是否计入。"""
    now = now_local_naive()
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

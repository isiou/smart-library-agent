"""官网最新消息的抓取与 AI 审核流程。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Comment
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import LatestNews, LatestNewsSyncRun
from app.prompts.news_prompt import build_review_prompt
from app.utils.datetimes import now_local_naive
from app.utils.executors import run_llm
from app.utils.json_extract import extract_json_array
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

SOURCES = {
    "latest": "https://library.xujc.com/zxzx/list.htm",
    "notice": "https://library.xujc.com/tzgg/list.htm",
    "lecture": "https://library.xujc.com/jzxx/list.htm",
}
_sync_lock = asyncio.Lock()
_DATE_RE = re.compile(r"20\d{2}[-./年]\s*\d{1,2}[-./月]\s*\d{1,2}日?")
_CONTENT_SELECTORS = (
    ".wp_articlecontent",
    "#wp_content_w",
    ".article-content",
    "article",
)
_MAX_CONTENT = 20000
_MAX_HTML = 200000
# 旧消息没有 content_html 时，每次同步最多回填这么多篇，避免把源站压垮。
_BACKFILL_LIMIT = 10

# 详情页要保留源网页的段落、表格与图片；其余标签/属性一律剥离。
# 这里不是通用 HTML 清洗器的替代品，只覆盖官网正文用到的结构。
_ALLOWED_HTML_TAGS = frozenset(
    {
        "a",
        "b",
        "blockquote",
        "br",
        "caption",
        "code",
        "col",
        "colgroup",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "figcaption",
        "figure",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "img",
        "li",
        "mark",
        "ol",
        "p",
        "pre",
        "s",
        "small",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)
_DROP_HTML_TAGS = frozenset(
    {
        "audio",
        "base",
        "button",
        "canvas",
        "embed",
        "form",
        "iframe",
        "input",
        "link",
        "meta",
        "noscript",
        "object",
        "script",
        "select",
        "style",
        "svg",
        "textarea",
        "video",
    }
)
_LAZY_IMG_ATTRS = ("data-src", "data-original", "data-lazy-src", "data-url")
_TABLE_ATTRS = frozenset({"align", "border", "cellpadding", "cellspacing", "width"})
_CELL_ATTRS = frozenset({"align", "colspan", "height", "rowspan", "scope", "valign", "width"})


def _clean_text(node) -> str:
    for el in node.select("script, style, iframe, noscript, .share, .print, .ewm"):
        el.decompose()
    return re.sub(r"\n{3,}", "\n\n", node.get_text("\n", strip=True)).strip()


def _attr_text(value) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    return str(value or "")


def _absolute_url(value, base_url: str) -> str:
    """只接受可展示的 http(s) 地址；相对地址按文章 URL 补全。"""
    text = _attr_text(value).strip()
    if not text or text.startswith(("#", "data:", "javascript:")):
        return ""
    candidate = urljoin(base_url, text)
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return candidate


def _first_srcset_url(value) -> str:
    for part in _attr_text(value).split(","):
        candidate = part.strip().split(" ")[0]
        if candidate:
            return candidate
    return ""


def _sanitize_article_html(raw_html: str, base_url: str) -> str:
    """把官网正文转成可安全 v-html 渲染的结构化 HTML。

    保留 `p` / 标题 / 列表 / `table` / `img` / 链接；删除脚本、事件属性、
    内联样式与站外协议。图片优先读 `data-src` 等懒加载属性，否则官网页面的
    占位图会把真实图片全部替换掉。链接和图片的相对地址按文章 URL 补全。
    """
    soup = BeautifulSoup((raw_html or "")[: _MAX_HTML * 2], "html.parser")
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    for tag in list(soup.find_all(True)):
        if tag.parent is None:
            continue
        name = tag.name.lower()
        if name in _DROP_HTML_TAGS:
            tag.decompose()
            continue
        if name not in _ALLOWED_HTML_TAGS:
            tag.unwrap()
            continue

        if name == "img":
            candidates = [tag.get(attr) for attr in _LAZY_IMG_ATTRS]
            candidates.append(tag.get("src"))
            candidates.append(_first_srcset_url(tag.get("srcset")))
            src = next(
                (candidate for value in candidates if (candidate := _absolute_url(value, base_url))),
                "",
            )
            if not src:
                tag.decompose()
                continue
            attrs = {
                "src": src,
                "alt": _attr_text(tag.get("alt") or tag.get("title")).strip(),
            }
            for attr in ("width", "height", "title"):
                value = _attr_text(tag.get(attr)).strip()
                if value:
                    attrs[attr] = value
            attrs["loading"] = "lazy"
            attrs["decoding"] = "async"
            # 官网正文允许任意外链图片：强制 no-referrer，避免把站内 URL 泄露给
            # 图片服务器（跟踪像素 / Referer 泄露）。与前端 markdown.js 的图片
            # 渲染规则对齐。
            attrs["referrerpolicy"] = "no-referrer"
            tag.attrs = attrs
            continue

        if name == "a":
            href = _absolute_url(tag.get("href"), base_url)
            attrs = {}
            if href:
                attrs.update({"href": href, "target": "_blank", "rel": "noopener noreferrer"})
            title = _attr_text(tag.get("title")).strip()
            if title:
                attrs["title"] = title
            tag.attrs = attrs
            continue

        if name in {"td", "th"}:
            keep = _CELL_ATTRS
        elif name == "table":
            keep = _TABLE_ATTRS
        elif name in {"col", "colgroup"}:
            keep = frozenset({"align", "span", "width"})
        else:
            keep = frozenset({"align", "start", "type"})
        tag.attrs = {
            key: _attr_text(value)
            for key, value in tag.attrs.items()
            if key in keep and _attr_text(value).strip()
        }

    return "".join(str(child) for child in soup.contents).strip()[:_MAX_HTML]


def _official_url(href: str, base: str) -> str | None:
    candidate = urljoin(base, href).split("#", 1)[0]
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.hostname != "library.xujc.com":
        return None
    if not parsed.path.endswith("/page.htm"):
        return None
    return candidate


def _parse_date(text: str) -> datetime | None:
    match = _DATE_RE.search(text or "")
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group())
    try:
        return datetime.strptime(digits[:8], "%Y%m%d")
    except ValueError:
        return None


async def _fetch_category(client: httpx.AsyncClient, category: str, list_url: str) -> list[dict]:
    response = await client.get(list_url)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "lxml")
    found: dict[str, dict] = {}
    for link in soup.select("a[href]"):
        title = " ".join(link.get_text(" ", strip=True).split())
        url = _official_url(link.get("href", ""), list_url)
        if not url or not title or len(title) < 3:
            continue
        parent_text = " ".join(link.parent.get_text(" ", strip=True).split())
        found.setdefault(
            url,
            {
                "category": category,
                "title": title[:500],
                "source_url": url,
                "published_at": _parse_date(parent_text),
            },
        )
    return list(found.values())[:10]


async def _fetch_article(client: httpx.AsyncClient, item: dict) -> dict:
    response = await client.get(item["source_url"])
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "lxml")
    title_node = soup.select_one("h1, .arti_title, .article-title")
    if title_node and title_node.get_text(strip=True):
        item["title"] = " ".join(title_node.get_text(" ", strip=True).split())[:500]
    article = next(
        (soup.select_one(selector) for selector in _CONTENT_SELECTORS if soup.select_one(selector)),
        None,
    )
    if article is None:
        article = soup.body or soup
    # 先取结构化 HTML（此时 article 还没被 _clean_text 改写），再取纯文本。
    item["content_html"] = _sanitize_article_html(str(article), item["source_url"])
    item["content"] = _clean_text(article)[:_MAX_CONTENT]
    item["summary"] = item["content"][:500] or None
    if item["published_at"] is None:
        item["published_at"] = _parse_date(soup.get_text(" ", strip=True))
    return item


def _review_batch(items: list[dict]) -> dict[str, tuple[bool, str]]:
    """审核官网内容；模型响应无法解析或模型报错时一律留待审。"""
    # `generate_text` 是 `document_service` 的模块级函数，不是类方法。
    # 写成 `DocumentService.generate_text(...)` 会在每次审核时抛 `AttributeError`，
    # 而 `review_pending` 会吞掉异常并把记录留在 pending ——
    # 表现成「同步成功但消息永远不出现在页面上」，日志里只有一行 warning。
    from app.services.document_service import generate_text

    payload = [
        {
            "url": i["source_url"],
            "title": i["title"],
            "content": i.get("content", "")[:8000],
        }
        for i in items
    ]
    prompt = build_review_prompt(json.dumps(payload, ensure_ascii=False))
    raw = generate_text(prompt, "", temperature=0.0)
    # 解析不出就抛 ValueError，由 review_pending 捕获后让这批记录继续待审；
    # {"items": [...]} 这类包装由 extract_json_array 的括号截取兜住。
    decoded = extract_json_array(raw)
    expected = {i["source_url"] for i in items}
    result = {}
    for row in decoded:
        if (
            not isinstance(row, dict)
            or row.get("url") not in expected
            or type(row.get("publish")) is not bool
        ):
            continue
        result[row["url"]] = (row["publish"], str(row.get("reason", ""))[:500])
    return result


async def review_pending(session: AsyncSession, limit: int = 10) -> tuple[int, int]:
    rows = (
        await session.scalars(
            select(LatestNews)
            .where(LatestNews.status == "pending")
            # 抓不到正文时只剩下一条题名占位，这种记录绝不自动发布。
            # 过滤必须下推到 SQL：先 LIMIT 再过滤会让最近 20 条短正文永久占满
            # 名额，更早的合格记录永远轮不到审核。
            .where(func.length(func.trim(func.coalesce(LatestNews.content, ""))) >= 30)
            .order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc())
            .limit(limit)
        )
    ).all()
    # 先把 ORM 行转成纯数据并释放读事务，再进入最多 4 次模型往返。
    payloads = [
        {
            "id": r.id,
            "source_url": r.source_url,
            "title": r.title,
            "content": r.content or "",
        }
        for r in rows
    ]
    await session.commit()

    published = rejected = 0
    for offset in range(0, len(payloads), 5):
        batch = payloads[offset : offset + 5]
        try:
            decisions = await run_llm(
                _review_batch,
                [
                    {
                        "source_url": item["source_url"],
                        "title": item["title"],
                        "content": item["content"],
                    }
                    for item in batch
                ],
                timeout=120,
            )
        except Exception:
            logger.exception("AI review of latest news failed; leaving records pending")
            continue
        for item in batch:
            decision = decisions.get(item["source_url"])
            if decision is None:
                continue
            row = await session.get(LatestNews, item["id"])
            if row is None:
                continue
            row.status = "published" if decision[0] else "rejected"
            row.review_reason = decision[1]
            row.reviewed_at = now_local_naive()
            published += int(decision[0])
            rejected += int(not decision[0])
        await session.commit()
    return published, rejected


def _dedupe_by_url(items: list[dict]) -> list[dict]:
    """按 `source_url` 去重，栏目取最先出现的那个。

    同一篇文章会同时挂在多个栏目下 —— 实测「信息资源建设指导小组」那一篇出现在
    最新资讯 / 通知公告 / 讲座信息三个列表里。

    不去重的话，同一个 `source_url` 会被 `session.add()` 两次，commit 时撞上
    `UNIQUE constraint failed: latest_news.source_url`，整个同步全部失败
    （不是只丢一条）。

    顺序即 `SOURCES` 的顺序（latest -> notice -> lecture），所以结果是确定的。
    抽成独立函数是为了能脱离数据库直接测 —— 这个缺陷值得一条回归用例。
    """
    deduped: dict[str, dict] = {}
    for item in items:
        deduped.setdefault(item["source_url"], item)
    return list(deduped.values())


async def sync_news(session_factory, trigger: str = "manual") -> LatestNewsSyncRun:
    if _sync_lock.locked():
        raise RuntimeError("最新消息同步正在进行，请稍后再试")
    async with _sync_lock, session_factory() as session:
        run = LatestNewsSyncRun(trigger=trigger, status="running", started_at=now_local_naive())
        session.add(run)
        await session.commit()
        await session.refresh(run)
        # 先把 id 取出来。
        # 下面 `except` 里的 `run.id` 看起来无害，但 `rollback()` 会让 ORM 实例过期，
        # 之后读任何属性都会触发一次懒加载 —— 那是在同步上下文里发起的 IO，
        # SQLAlchemy 会抛 `MissingGreenlet`，把真正的异常彻底盖掉。
        # 实测就是这样：真实错误是 source_url 唯一约束冲突，日志里看到的却是
        # 「greenlet_spawn has not been called」，完全指不到问题所在。
        run_id = run.id
        try:
            async with httpx.AsyncClient(
                timeout=25,
                follow_redirects=False,
                headers={"User-Agent": "XUJC-Library-NewsBot/1.0"},
            ) as client:
                listed = []
                source_errors = []
                for category, url in SOURCES.items():
                    try:
                        listed.extend(await _fetch_category(client, category, url))
                    except Exception as exc:
                        logger.warning(
                            "Unable to fetch latest-news category %s",
                            category,
                            exc_info=True,
                        )
                        source_errors.append(f"{category}: {exc}")
                if source_errors and not listed:
                    raise RuntimeError("全部官网栏目均同步失败：" + "；".join(source_errors))

                # 跨栏目去重：同一篇文章会同时挂在多个栏目下，不去重会让
                # commit 撞上 `UNIQUE constraint failed: latest_news.source_url`，
                # 整个同步全部失败。详见 `_dedupe_by_url` 的说明。
                listed = _dedupe_by_url(listed)

                run.fetched = len(listed)
                existing_rows = (
                    list(
                        (
                            await session.scalars(
                                select(LatestNews).where(
                                    LatestNews.source_url.in_([i["source_url"] for i in listed])
                                )
                            )
                        ).all()
                    )
                    if listed
                    else []
                )
                existing = {row.source_url for row in existing_rows}
                fresh = [i for i in listed if i["source_url"] not in existing]

                # 只有纯文本的记录没有结构化 HTML，而详情页要显示表格与图片，必须补抓。
                # 每次有界回填，失败的条目会在下一次同步继续尝试。
                for row in [r for r in existing_rows if not r.content_html][:_BACKFILL_LIMIT]:
                    article = {
                        "category": row.category,
                        "title": row.title,
                        "source_url": row.source_url,
                        "published_at": row.published_at,
                    }
                    try:
                        await _fetch_article(client, article)
                    except Exception:
                        logger.warning(
                            "Unable to backfill news article %s",
                            row.source_url,
                            exc_info=True,
                        )
                        continue
                    if article.get("content_html"):
                        row.content_html = article["content_html"]
                    if len((article.get("content") or "").strip()) >= 30:
                        row.content = article["content"]
                        row.summary = article.get("summary") or row.summary
                # 正文请求有界且串行，避免把源站压垮。
                for item in fresh:
                    try:
                        await _fetch_article(client, item)
                    except Exception:
                        logger.warning(
                            "Unable to fetch news article %s",
                            item["source_url"],
                            exc_info=True,
                        )
                        item["content"] = item.get("content", "")
                        item["summary"] = None
                    if len((item.get("content") or "").strip()) < 30:
                        item["review_reason"] = "官网正文暂时无法完整获取，等待管理员核验"
                now = now_local_naive()
                for item in fresh:
                    session.add(LatestNews(**item, last_seen_at=now, status="pending"))
                if existing:
                    # 已存在条目只续 `last_seen_at`：`existing` 正是 listed 里已入库的
                    # 那部分 URL，合并成一条 IN 更新，不再逐行各发一次 UPDATE 往返。
                    await session.execute(
                        LatestNews.__table__.update()
                        .where(LatestNews.source_url.in_(existing))
                        .values(last_seen_at=now)
                    )
                run.added = len(fresh)
                await session.commit()
            run.published, run.rejected = await review_pending(session, limit=20)
            run.pending = int(
                (
                    await session.scalar(
                        select(func.count()).select_from(LatestNews).where(LatestNews.status == "pending")
                    )
                )
                or 0
            )
            run.status = "partial" if source_errors else "completed"
            if source_errors:
                run.error = "部分栏目同步失败：" + "；".join(source_errors)[:1800]
        except Exception as exc:
            await session.rollback()
            # 用先前取出的 `run_id`，不要在这里读 `run.id`。
            # rollback 会让实例过期，读属性会在同步上下文里触发懒加载并抛
            # `MissingGreenlet` —— 真正的异常（比如唯一约束冲突）就此丢失。
            run = await session.get(LatestNewsSyncRun, run_id)
            run.status = "failed"
            run.error = str(exc)[:2000]
            logger.exception("Latest news sync failed")
        finally:
            run.finished_at = now_local_naive()
            await session.commit()
            await session.refresh(run)
        return run


async def hourly_sync_loop(session_factory) -> None:
    """启动时立刻同步一次，之后按落库配置的间隔执行；关闭时短暂轮询等待启用。

    循环骨架（读配置 → 启用时执行 → 异常记日志 → 按配置睡眠）收口到
    `configurable_sync_loop`（BE-11），本服务只提供执行回调。运行记录由
    `sync_news` 自己写 `latest_news_sync_runs`，不走壳的 `sync_runs` 记录。
    """
    from app.services.sync_admin_service import configurable_sync_loop

    async def _work(_setting: dict) -> None:
        await sync_news(session_factory, trigger="scheduled")

    await configurable_sync_loop(session_factory, "latest_news", _work, record=False, log=logger)


async def list_news(
    session: AsyncSession,
    *,
    category: str = "",
    q: str = "",
    status: str = "published",
    page: int = 1,
    size: int = 20,
):
    stmt = select(LatestNews)
    count_stmt = select(func.count()).select_from(LatestNews)
    if status:
        stmt = stmt.where(LatestNews.status == status)
        count_stmt = count_stmt.where(LatestNews.status == status)
    if category:
        stmt = stmt.where(LatestNews.category == category)
        count_stmt = count_stmt.where(LatestNews.category == category)
    if q:
        term = f"%{escape_like(q[:100])}%"
        where = or_(
            LatestNews.title.ilike(term, escape="\\"),
            LatestNews.summary.ilike(term, escape="\\"),
            LatestNews.content.ilike(term, escape="\\"),
        )
        stmt = stmt.where(where)
        count_stmt = count_stmt.where(where)
    total = int((await session.scalar(count_stmt)) or 0)
    rows = (
        await session.scalars(
            stmt.order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()
    return rows, total

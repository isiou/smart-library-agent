"""官网服务指南、规章与活动档案同步"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import OFFICIAL_CONTENT_MONTHS
from app.database.models import KnowledgeEntry, ReadingArticle, Regulation
from app.services.knowledge_vector_service import vectorize_entry
from app.services.rag_service import RAGService
from app.utils.datetimes import now_local_naive


logger = logging.getLogger(__name__)

BASE_URL = "https://library.xujc.com"
USER_AGENT = "AI-Library/0.1 (official content sync)"
MAX_PAGES = 10
MAX_CONTENT = 20000
SUMMARY_CHARS = 180
_sync_lock = asyncio.Lock()

READING_PROJECTS: tuple[tuple[str, str], ...] = (
    ("zwjwdsdsjfa", "在“嘉”读书读书节方案"),
    ("AIxlzt", "AI系列专题"),
    ("mykt", "“嘉图艺课”美育工作坊"),
    ("hlydwzsjjds", "“活力阅读”知识竞技大赛"),
    ("w4w23sjdsrwxlzt", "“4.23世界读书日”系列专题"),
    ("jxt", "嘉学堂"),
    ("bnyd_7582", "伴你夜读"),
    ("mssl", "名师沙龙"),
    ("30fzmsjt", "30分钟名师讲坛"),
    ("wmdjrwwhyctwhxlzt", "我们的节日"),
    ("ydxtg", "悦读星推官"),
    ("xxsyds", "信息素养大赛"),
    ("ypds", "影评大赛"),
    ("spds", "书评大赛"),
    ("jwynr", "“嘉”有能人"),
    ("dsh", "读书会"),
    ("wsjydtz", "无手机阅读挑战"),
    ("byj", "毕业季"),
    ("yxj", "迎新季"),
    ("szsl", "手作沙龙"),
    ("4555", "艺术展览"),
)

# 仅导入数据库未覆盖的读者服务说明
SERVICE_GUIDES: tuple[tuple[str, str, str], ...] = (
    ("书香速达", "sxsd", "通用资料"),
    ("信息素养教育", "xxsyjy", "通用资料"),
    ("学科服务", "xkfw", "通用资料"),
    ("课题服务", "ktjs", "通用资料"),
    ("自建数据库", "zjsjk_7861", "通用资料"),
    ("共享平台", "gxpt", "通用资料"),
    ("资源荐购", "zyjg", "通用资料"),
)

# 仅补充现有规章未覆盖的主题
RULE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("bklmzw", "备考联盟座位", "service"),
    ("jfzz", "积分专座", "service"),
    ("zwgl", "座位管理", "conduct"),
    ("xwbz", "校外办证", "service"),
)
RULE_STATIC_PAGES: tuple[tuple[str, str, str], ...] = (
    ("jfgz", "积分规则", "service"),
    ("ytsgz", "研讨室管理", "service"),
)
RULE_OTHER_TITLES: tuple[tuple[str, str], ...] = (("展厅使用规定", "service"),)
# 跳过已有手工版本覆盖的主题
SKIP_RULE_TITLES = {
    "座位管理规则",
    "厦门大学嘉庚学院图书馆关于违规行为及占座物品管理与领取的规定",
    "捐赠图书条例",
}

_TITLE_NOISE = re.compile(r"[\s\u3000“”\"'‘’·・，。！？：:；;（）()《》<>【】\[\]/\\—\-_]+")
_PREFIXES = re.compile(r"^(活动报名|活动预告|活动通知|报名|预告|通知)[丨｜|:：\s]*")
_DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")


def normalize_title(value: str) -> str:
    """生成用于去重的标题键

    Args:
        value: 文本结果

    Returns:
        文本结果
    """
    text = _PREFIXES.sub("", (value or "").strip())
    return _TITLE_NOISE.sub("", text).lower()


SKIP_RULE_TITLES_NORMALIZED = {normalize_title(title) for title in SKIP_RULE_TITLES}


def _clean(text: str | None) -> str:
    """清理信息"""
    return re.sub(r"[ \t]+", " ", (text or "").strip())


def _absolute(base: str, href: str) -> str:
    """absolute信息"""
    return urljoin(base, href or "").split("#", 1)[0]


def _parse_date(value: str) -> date | None:
    """解析日期信息"""
    match = _DATE_RE.search(value or "")
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(0))
    except ValueError:
        return None


def parse_list_items(html: str, base_url: str) -> list[dict]:
    """解析列表页条目

    Args:
        html: 文本结果
        base_url: 文本结果

    Returns:
        处理结果
    """
    soup = BeautifulSoup(html or "", "html.parser")
    items: list[dict] = []
    for li in soup.select("ul.NUDT-list05 li"):
        link = li.find("a", href=True)
        if not link:
            continue
        title = _clean(link.get_text(" ", strip=True))
        if not title:
            continue
        date_node = li.select_one(".item-date06")
        items.append(
            {
                "title": title,
                "published_at": (_parse_date(date_node.get_text(" ", strip=True)) if date_node else None),
                "source_url": _absolute(base_url, link["href"]),
            }
        )
    return items


def parse_page_count(html: str) -> int:
    """从页码文本解析总页数

    Args:
        html: 文本结果

    Returns:
        整数结果
    """
    match = re.search(
        r"页码\s*\d+\s*/\s*(\d+)",
        BeautifulSoup(html or "", "html.parser").get_text(" "),
    )
    return int(match.group(1)) if match else 1


def parse_article_text(html: str) -> str:
    """按块级元素抽取正文

    Args:
        html: 文本结果

    Returns:
        文本结果
    """
    soup = BeautifulSoup(html or "", "html.parser")
    for node in soup(["script", "style", "noscript", "iframe", "form", "button"]):
        node.decompose()
    main = (
        soup.select_one(".wp_articlecontent")
        or soup.select_one("#wp_content_w")
        or soup.select_one(".article-content")
        or soup.select_one("article")
        or soup.body
    )
    if main is None:
        return ""
    text = _render_text(main)
    lines = [_clean(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)[:MAX_CONTENT]


_BLOCK_TAGS = {
    "article",
    "blockquote",
    "dd",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "ol",
    "p",
    "pre",
    "section",
    "td",
    "th",
    "tr",
    "ul",
}


def _render_text(node) -> str:
    """递归渲染正文 HTML"""
    if isinstance(node, str):
        return node
    if getattr(node, "name", None) is None:
        return ""
    if node.name == "br":
        return "\n"
    if node.name == "table":
        rows: list[str] = []
        for row in node.find_all("tr"):
            cells = [_clean(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"])]
            if any(cells):
                rows.append(" | ".join(cells))
        return "\n" + "\n".join(rows) + "\n"
    inner = "".join(_render_text(child) for child in node.children)
    if node.name in _BLOCK_TAGS:
        return f"\n{inner}\n"
    return inner


def summarize(text: str) -> str:
    """压缩空白并截断为摘要

    Args:
        text: 文本结果

    Returns:
        文本结果
    """
    compact = re.sub(r"\s+", " ", text or "").strip()
    return compact[:SUMMARY_CHARS]


async def _fetch(client: httpx.AsyncClient, url: str) -> str | None:
    """抓取单页 HTML"""
    try:
        response = await client.get(url)
        if 300 <= response.status_code < 400:
            # 重定向按失败处理
            logger.warning("官网内容 %s 返回重定向 %s", url, response.status_code)
            return None
        if response.status_code >= 400:
            logger.warning("官网内容 %s 返回 %s", url, response.status_code)
            return None
        return response.text
    except httpx.HTTPError as exc:
        logger.warning("官网内容 %s 抓取失败：%s", url, exc)
        return None


_ALLOWED_FETCH_SCHEMES = ("http", "https")
# 出站抓取唯一允许的主机
_ALLOWED_FETCH_HOST = (urlsplit(BASE_URL).hostname or "").lower()


def _is_allowed_fetch_url(url: str) -> bool:
    """校验抓取地址仍在官网主机上"""
    parsed = urlsplit((url or "").strip())
    if parsed.scheme.lower() not in _ALLOWED_FETCH_SCHEMES:
        return False
    return (parsed.hostname or "").lower() == _ALLOWED_FETCH_HOST


async def _fetch_article(client: httpx.AsyncClient, url: str) -> str:
    """校验主机后抓取文章正文"""
    if not _is_allowed_fetch_url(url):
        # 日志只记主机名以避免控制字符注入
        logger.warning(
            "跳过非官网链接，主机名 %s",
            urlsplit((url or "").strip()).hostname or "-",
        )
        return ""
    html = await _fetch(client, url)
    return parse_article_text(html or "")


def _existing_title_set(titles: list[str]) -> set[str]:
    """existing标题设置信息"""
    return {normalize_title(title) for title in titles if title}


async def _index_knowledge(entry: KnowledgeEntry, session: AsyncSession) -> None:
    """在事务外为知识条目建索引"""
    try:
        written, version = await asyncio.to_thread(vectorize_entry, entry, upgrade=True)
        entry.is_vectorized = written > 0
        entry.vectorization_version = version
        await session.commit()
    except Exception:
        logger.exception("Failed to vectorize imported knowledge entry %s", entry.id)
        entry.is_vectorized = False
        await session.commit()


async def _index_regulation(regulation: Regulation, session: AsyncSession) -> None:
    """在事务外为规章建索引"""
    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=regulation.id,
            content=regulation.content,
            title=regulation.title,
            category=regulation.category or "service",
            source="图书馆官网",
            collection_name="regulations",
            chunked=False,
        )
        regulation.is_vectorized = written > 0
        await session.commit()
    except Exception:
        logger.exception("Failed to vectorize imported regulation %s", regulation.id)
        regulation.is_vectorized = False
        await session.commit()


async def sync_service_guides(session: AsyncSession, client: httpx.AsyncClient) -> dict:
    """将官网服务说明写入知识库

    Args:
        session: 会话参数
        client: 客户端参数

    Returns:
        字典结果
    """
    existing_titles = _existing_title_set(
        list((await session.execute(select(KnowledgeEntry.title))).scalars().all())
        + list((await session.execute(select(Regulation.title))).scalars().all())
    )
    # 抓取前结束读事务
    await session.commit()
    stats = {"created": 0, "updated": 0, "skipped": 0, "failed": 0}
    for title, path, category in SERVICE_GUIDES:
        url = f"{BASE_URL}/{path}/list.htm"
        html = await _fetch(client, url)
        content = parse_article_text(html or "")
        if len(content) < 50:
            stats["skipped"] += 1
            continue
        existing = await session.scalar(select(KnowledgeEntry).where(KnowledgeEntry.source_url == url))
        if existing:
            if existing.source != "图书馆官网":
                stats["skipped"] += 1
                continue
            if existing.content != content or existing.title != title or existing.category != category:
                existing.title = title
                existing.content = content
                existing.category = category
                await session.commit()
                await _index_knowledge(existing, session)
                stats["updated"] += 1
            else:
                stats["skipped"] += 1
            continue
        if normalize_title(title) in existing_titles:
            stats["skipped"] += 1
            continue
        entry = KnowledgeEntry(
            title=title,
            content=content,
            category=category,
            source="图书馆官网",
            source_url=url,
            status="completed",
            is_vectorized=False,
        )
        session.add(entry)
        # 提交后再在事务外嵌入
        await session.commit()
        await _index_knowledge(entry, session)
        existing_titles.add(normalize_title(title))
        stats["created"] += 1
    return stats


async def sync_regulations(session: AsyncSession, client: httpx.AsyncClient) -> dict:
    """导入官网读者规章

    Args:
        session: 会话参数
        client: 客户端参数

    Returns:
        字典结果
    """
    existing_urls = set((await session.execute(select(Regulation.source_url))).scalars().all())
    existing_titles = _existing_title_set(
        list((await session.execute(select(Regulation.title))).scalars().all())
    )
    await session.commit()
    stats = {"created": 0, "updated": 0, "skipped": 0, "failed": 0}

    async def upsert(title: str, content: str, url: str, category: str) -> None:
        """upsert信息

        Args:
            title: 文本结果
            content: 文本结果
            url: 文本结果
            category: 文本结果
        """
        if len(content) < 50 or normalize_title(title) in SKIP_RULE_TITLES_NORMALIZED:
            stats["skipped"] += 1
            return
        existing = await session.scalar(select(Regulation).where(Regulation.source_url == url))
        if existing:
            if existing.content != content or existing.category != category:
                existing.title = title
                existing.content = content
                existing.category = category
                await session.commit()
                await _index_regulation(existing, session)
                stats["updated"] += 1
            else:
                stats["skipped"] += 1
            return
        if normalize_title(title) in existing_titles:
            stats["skipped"] += 1
            return
        regulation = Regulation(
            title=title,
            content=content,
            category=category,
            source_url=url,
            is_vectorized=False,
        )
        session.add(regulation)
        # 提交后再在事务外嵌入
        await session.commit()
        await _index_regulation(regulation, session)
        existing_titles.add(normalize_title(title))
        stats["created"] += 1

    for key, _label, category in RULE_COLUMNS:
        list_url = f"{BASE_URL}/{key}/list.htm"
        html = await _fetch(client, list_url)
        if not html:
            stats["failed"] += 1
            continue
        for item in parse_list_items(html, list_url):
            if item["title"] in SKIP_RULE_TITLES:
                stats["skipped"] += 1
                continue
            content = await _fetch_article(client, item["source_url"])
            await upsert(item["title"], content, item["source_url"], category)

    for key, label, category in RULE_STATIC_PAGES:
        url = f"{BASE_URL}/{key}/list.htm"
        if url in existing_urls:
            stats["skipped"] += 1
            continue
        content = await _fetch_article(client, url)
        await upsert(label, content, url, category)

    list_url = f"{BASE_URL}/zt_7935/list.htm"
    html = await _fetch(client, list_url)
    if html:
        for item in parse_list_items(html, list_url):
            if item["title"] not in {title for title, _ in RULE_OTHER_TITLES}:
                continue
            category = next(category for title, category in RULE_OTHER_TITLES if title == item["title"])
            content = await _fetch_article(client, item["source_url"])
            await upsert(item["title"], content, item["source_url"], category)
    return stats


async def sync_reading_articles(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    months: int = OFFICIAL_CONTENT_MONTHS,
) -> dict:
    """将近期阅读活动写入档案表

    Args:
        session: 会话参数
        client: 客户端参数
        months: 整数结果

    Returns:
        字典结果
    """
    # 统一使用北京时间计算窗口
    cutoff = now_local_naive().date() - timedelta(days=months * 31)
    stats = {"created": 0, "updated": 0, "skipped": 0, "failed": 0}
    seen: set[str] = set()

    for project_key, project_label in READING_PROJECTS:
        list_url = f"{BASE_URL}/{project_key}/list.htm"
        html = await _fetch(client, list_url)
        if not html:
            stats["failed"] += 1
            continue
        pages = min(MAX_PAGES, parse_page_count(html))
        collected: list[dict] = []
        for page in range(1, pages + 1):
            page_html = (
                html if page == 1 else await _fetch(client, f"{BASE_URL}/{project_key}/list{page}.htm")
            )
            if not page_html:
                stats["failed"] += 1
                break
            items = parse_list_items(page_html, list_url)
            if not items:
                break
            reached_old = False
            for item in items:
                published = item["published_at"]
                if published is None or published < cutoff:
                    reached_old = True
                    continue
                collect_key = f"{published.isoformat()}:{normalize_title(item['title'])}"
                if collect_key in seen:
                    stats["skipped"] += 1
                    continue
                seen.add(collect_key)
                item["project_key"] = project_key
                item["project_label"] = project_label
                item["is_external"] = not item["source_url"].startswith(BASE_URL)
                collected.append(item)
            if reached_old:
                break

        # 一次性读取已有行避免共享会话并发
        known_urls = [item["source_url"] for item in collected]
        known: dict[str, ReadingArticle] = {}
        if known_urls:
            rows = (
                await session.execute(select(ReadingArticle).where(ReadingArticle.source_url.in_(known_urls)))
            ).scalars()
            known = {row.source_url: row for row in rows}
        # 请求正文前结束读事务
        await session.commit()

        async def enrich(item: dict, semaphore: asyncio.Semaphore, known=known) -> None:
            """enrich信息

            Args:
                item: 字典结果
                semaphore: 参数值
                known: 参数值
            """
            if item["is_external"]:
                return
            existing = known.get(item["source_url"])
            if existing and existing.summary:
                item["summary"] = existing.summary
                return
            async with semaphore:
                content = await _fetch_article(client, item["source_url"])
            item["summary"] = summarize(content)

        semaphore = asyncio.Semaphore(6)
        await asyncio.gather(*(enrich(item, semaphore) for item in collected))

        for item in collected:
            existing = known.get(item["source_url"])
            if existing:
                changed = (
                    existing.title != item["title"]
                    or existing.project_key != item["project_key"]
                    or existing.published_at != item["published_at"]
                    or (item.get("summary") and existing.summary != item["summary"])
                )
                if changed:
                    existing.title = item["title"]
                    existing.project_key = item["project_key"]
                    existing.project_label = item["project_label"]
                    existing.published_at = item["published_at"]
                    existing.is_external = item["is_external"]
                    if item.get("summary"):
                        existing.summary = item["summary"]
                    stats["updated"] += 1
                else:
                    stats["skipped"] += 1
            else:
                session.add(
                    ReadingArticle(
                        project_key=item["project_key"],
                        project_label=item["project_label"],
                        title=item["title"],
                        summary=item.get("summary") or None,
                        published_at=item["published_at"],
                        source_url=item["source_url"],
                        is_external=item["is_external"],
                    )
                )
                stats["created"] += 1
        await session.commit()
    return stats


async def sync_all(session: AsyncSession, *, months: int = OFFICIAL_CONTENT_MONTHS) -> dict:
    """同步三类官网内容

    Args:
        session: 会话参数
        months: 整数结果

    Returns:
        字典结果
    """
    async with _sync_lock:
        headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
        result = {}
        # 禁止跟随重定向以防绕过主机校验
        async with httpx.AsyncClient(timeout=25, follow_redirects=False, headers=headers) as client:
            sections = (
                ("guides", lambda: sync_service_guides(session, client)),
                ("regulations", lambda: sync_regulations(session, client)),
                (
                    "reading",
                    lambda: sync_reading_articles(session, client, months=months),
                ),
            )
            for key, run in sections:
                try:
                    result[key] = await run()
                except Exception:
                    # 单类失败时回滚会话后继续
                    logger.exception("Official content sync section failed: %s", key)
                    await session.rollback()
                    result[key] = {
                        "created": 0,
                        "updated": 0,
                        "skipped": 0,
                        "failed": 1,
                    }
        logger.info("官网内容同步结果 %s", result)
        return result


async def sync_loop(session_factory) -> None:
    """周期同步官网内容

    Args:
        session_factory: 参数值

    Returns:
        无返回结果
    """
    from app.services.sync_admin_service import configurable_sync_loop

    async def _work(setting: dict) -> tuple[str, dict]:
        # 每轮读取最新配置值
        """work信息"""
        months = setting["months"] or OFFICIAL_CONTENT_MONTHS
        async with session_factory() as session:
            result = await sync_all(session, months=months)
        failed = sum(
            int((result.get(key) or {}).get("failed", 0)) for key in ("guides", "regulations", "reading")
        )
        return ("success" if failed == 0 else "partial"), result

    await configurable_sync_loop(session_factory, "official_content", _work, log=logger)

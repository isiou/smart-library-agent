"""OPAC 热门榜与官网书单快照同步"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS,
    OPAC_BASE_URL,
    OPAC_TIMEOUT_SECONDS,
)
from app.database.models import CatalogHighlight, CatalogHighlightSync
from app.services.catalog_models import (
    CatalogHighlightGroup,
    CatalogHighlightItem,
    CatalogHighlightsResponse,
    CatalogHighlightSyncResult,
)
from app.utils.datetimes import as_local_iso, now_local_naive


logger = logging.getLogger(__name__)

_LIBRARY_BASE = "https://library.xujc.com"
_LIBRARY_HOME = f"{_LIBRARY_BASE}/"
_OPAC_BASE = OPAC_BASE_URL.rstrip("/")
_HEADERS = {
    "User-Agent": "AI-Library/0.1 (catalog highlights)",
    "Accept": "text/html,application/xhtml+xml",
}
_MARC_RE = re.compile(r"[?&]marc_no=(\d+)")
_SEARCH_COUNT_RE = re.compile(r"^(.*?)\s*[（(]\s*(\d+)\s*[）)]\s*$")
_PUBLICATION_RE = re.compile(r"^(.*?)\s*(\[?(?:19|20)\d{2}\]?)\s*$")
_STAR_RE = re.compile(r"star(\d)", re.I)

_sync_lock = asyncio.Lock()


@dataclass(frozen=True)
class HighlightGroupSpec:
    """热门推荐组的来源与抓取地址"""

    source: str
    kind: str
    label: str
    description: str
    url: str
    more_url: str
    tab_id: str = ""


OPAC_SPECS = (
    HighlightGroupSpec(
        source="opac",
        kind="borrow",
        label="热门借阅",
        description="近 3 个月借阅次数",
        url=f"{_OPAC_BASE}/top/top_lend.php",
        more_url=f"{_OPAC_BASE}/top/top_lend.php",
    ),
    HighlightGroupSpec(
        source="opac",
        kind="score",
        label="热门评分",
        description="读者总体评价",
        url=f"{_OPAC_BASE}/top/top_score.php?cls_no=ALL&sort=score",
        more_url=f"{_OPAC_BASE}/top/top_score.php",
    ),
    HighlightGroupSpec(
        source="opac",
        kind="favorite",
        label="热门收藏",
        description="读者收藏人次",
        url=f"{_OPAC_BASE}/top/top_shelf.php",
        more_url=f"{_OPAC_BASE}/top/top_shelf.php",
    ),
    HighlightGroupSpec(
        source="opac",
        kind="view",
        label="热门浏览",
        description="书目浏览次数",
        url=f"{_OPAC_BASE}/top/top_book.php",
        more_url=f"{_OPAC_BASE}/top/top_book.php",
    ),
    HighlightGroupSpec(
        source="opac",
        kind="search",
        label="热门检索词",
        description="近 1 个月检索次数",
        url=f"{_OPAC_BASE}/opac/top100_adv.php",
        more_url=f"{_OPAC_BASE}/opac/top100_adv.php",
    ),
)

LIBRARY_TAB_SPECS = (
    HighlightGroupSpec(
        source="library",
        kind="borrow_ranking",
        label="嘉圖借阅榜",
        description="馆员整理的图书借阅榜单",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/wwjtwtsjybdw_7884/list.htm",
        tab_id="jtbd",
    ),
    HighlightGroupSpec(
        source="library",
        kind="meet_book",
        label="遇见Book",
        description="精读图书推荐",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/yjBookwjdtstjw/list.htm",
        tab_id="yjbk",
    ),
    HighlightGroupSpec(
        source="library",
        kind="topic_list",
        label="专题书单",
        description="按主题整理的书单",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/ztsd_7886/list.htm",
        tab_id="ztsd",
    ),
    HighlightGroupSpec(
        source="library",
        kind="award",
        label="获奖图书",
        description="获奖图书推荐",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/lxwxj/list.htm",
        tab_id="recommend",
    ),
    HighlightGroupSpec(
        source="library",
        kind="seasonal",
        label="节日节气书单",
        description="节日与节气主题书单",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/mdwxj/list.htm",
        tab_id="time",
    ),
    HighlightGroupSpec(
        source="library",
        kind="scan_read",
        label="码上看书",
        description="扫码阅读推荐",
        url=_LIBRARY_HOME,
        more_url=f"{_LIBRARY_BASE}/snawxj/list.htm",
        tab_id="data",
    ),
    HighlightGroupSpec(
        source="library",
        kind="new_books",
        label="新书快报",
        description="图书馆官网新书推广",
        url=f"{_LIBRARY_BASE}/wjwyxs/list.htm",
        more_url=f"{_LIBRARY_BASE}/wjwyxs/list.htm",
    ),
)

GROUP_SPECS = OPAC_SPECS + LIBRARY_TAB_SPECS


class CatalogHighlightError(RuntimeError):
    """热门推荐页抓取或解析失败"""


def _clean(value: Any) -> str:
    """清理信息"""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _absolute(base: str, href: str) -> str:
    """absolute信息"""
    return urljoin(base, (href or "").strip())


def _strip_prefix(value: str, prefixes: tuple[str, ...]) -> str:
    """去除前缀信息"""
    text = _clean(value)
    for prefix in prefixes:
        if text.startswith(prefix):
            return text[len(prefix) :].strip()
    return text


def _title(value: str, *, is_book: bool) -> str:
    """标题信息"""
    text = _clean(value)
    if is_book and not text.startswith("《"):
        # 为缺书名号的卡片补全展示标记
        return f"《{text.rstrip('》')}》"
    return text


def _publication(value: str) -> tuple[str, str]:
    """publication信息"""
    text = _clean(value)
    if not text:
        return "", ""
    match = _PUBLICATION_RE.match(text)
    if not match:
        return text, ""
    return _clean(match.group(1)), match.group(2).strip("[]")


def _marc_no(href: str) -> str:
    """marc信息"""
    match = _MARC_RE.search(href or "")
    return match.group(1) if match else ""


def _item(
    spec: HighlightGroupSpec,
    *,
    rank: int,
    title: str,
    marc_no: str = "",
    author: str = "",
    publisher: str = "",
    call_no: str = "",
    cover_url: str = "",
    source_url: str = "",
    metric_name: str = "",
    metric_value: str = "",
    summary: str = "",
    item_type: str = "book",
    published_at: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """条目信息

    Args:
        spec: 参数值
        rank: 整数结果
        title: 文本结果
        marc_no: 文本结果
        author: 文本结果
        publisher: 文本结果
        call_no: 文本结果
        cover_url: 文本结果
        source_url: 文本结果
        metric_name: 文本结果
        metric_value: 文本结果
        summary: 文本结果
        item_type: 文本结果
        published_at: 文本结果
        extra: 参数值

    Returns:
        处理结果
    """
    return {
        "source": spec.source,
        "kind": spec.kind,
        "scope": "ALL",
        "rank": rank,
        "marc_no": marc_no,
        "title": title,
        "author": author,
        "publisher": publisher,
        "call_no": call_no,
        "cover_url": cover_url,
        "source_url": source_url,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "summary": summary,
        "item_type": item_type,
        "published_at": published_at,
        "extra": extra or {},
    }


def _parse_opac_table(html: str, spec: HighlightGroupSpec) -> list[dict[str, Any]]:
    """解析 OPAC 榜单表格为条目列表"""
    soup = BeautifulSoup(html or "", "html.parser")
    table = soup.select_one("table.table_line") or soup.select_one("table")
    if table is None:
        return []

    items: list[dict[str, Any]] = []
    for tr in table.select("tr"):
        cells = tr.find_all("td")
        if len(cells) < 5:
            continue
        texts = [_clean(cell.get_text(" ", strip=True)) for cell in cells]
        rank_text = texts[0]
        if not rank_text.isdigit():
            continue
        rank = int(rank_text)
        title_cell = cells[1]
        link = title_cell.find("a", href=True)
        title = _clean(link.get_text(" ", strip=True) if link else title_cell.get_text(" ", strip=True))
        if not title:
            continue
        href = _absolute(spec.url, link["href"] if link else "")
        marc_no = _marc_no(href)
        source_url = href or spec.more_url
        publisher, published_at = _publication(texts[3])
        item = _item(
            spec,
            rank=rank,
            title=title,
            marc_no=marc_no,
            author=texts[2],
            publisher=publisher,
            call_no=texts[4],
            source_url=source_url,
            published_at=published_at,
            extra={"raw_publication": texts[3]},
        )

        if spec.kind == "borrow":
            item["metric_name"] = "借阅册次"
            item["metric_value"] = texts[6] if len(texts) > 6 else ""
            item["extra"].update(
                {
                    "holdings": texts[5] if len(texts) > 5 else "",
                    "borrow_ratio": texts[7] if len(texts) > 7 else "",
                    "period": "近 3 个月",
                }
            )
        elif spec.kind == "score":
            image = cells[5].find("img") if len(cells) > 5 else None
            stars = _STAR_RE.search(image.get("src", "")) if image else None
            item["metric_name"] = "总体评价"
            item["metric_value"] = f"{stars.group(1)} 星" if stars else ""
            item["extra"]["rating_count"] = texts[6] if len(texts) > 6 else ""
        elif spec.kind == "favorite":
            item["metric_name"] = "收藏人次"
            item["metric_value"] = texts[5] if len(texts) > 5 else ""
        elif spec.kind == "view":
            item["metric_name"] = "浏览次数"
            item["metric_value"] = texts[5] if len(texts) > 5 else ""
        items.append(item)
    return items


def _parse_hot_searches(html: str, spec: HighlightGroupSpec) -> list[dict[str, Any]]:
    """解析热门检索词表格"""
    soup = BeautifulSoup(html or "", "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cell in soup.select("table td"):
        text = _clean(cell.get_text(" ", strip=True))
        match = _SEARCH_COUNT_RE.match(text)
        if not match:
            continue
        term = _clean(match.group(1))
        if not term or term in seen:
            continue
        seen.add(term)
        link = cell.find("a", href=True)
        href = _absolute(spec.url, link["href"] if link else "")
        items.append(
            _item(
                spec,
                rank=len(items) + 1,
                title=term,
                source_url=href or spec.more_url,
                metric_name="检索次数",
                metric_value=match.group(2),
                item_type="search",
            )
        )
    return items


def _parse_library_home(html: str) -> dict[str, list[dict[str, Any]]]:
    """解析官网首页书单卡片"""
    soup = BeautifulSoup(html or "", "html.parser")
    parsed: dict[str, list[dict[str, Any]]] = {}
    for spec in LIBRARY_TAB_SPECS:
        if not spec.tab_id:
            continue
        tab = soup.find(id=spec.tab_id)
        if tab is None:
            continue
        rows: list[dict[str, Any]] = []
        for card in tab.select(".book-card"):
            link = card.select_one("a[href]")
            if link is None:
                continue
            href = _clean(link.get("href"))
            if not href or href.startswith("javascript:"):
                continue
            title_node = card.select_one(".book-title")
            raw_title = title_node.get_text(" ", strip=True) if title_node else ""
            if not _clean(raw_title):
                continue
            author_node = card.select_one(".book-author")
            author = _strip_prefix(
                author_node.get_text(" ", strip=True) if author_node else "",
                ("作者：", "作者:"),
            )
            call_no = ""
            publisher = ""
            for meta in card.select(".book-meta span"):
                text = _clean(meta.get_text(" ", strip=True))
                if text.startswith(("索书号：", "索书号:")):
                    call_no = _strip_prefix(text, ("索书号：", "索书号:"))
                elif text.startswith(("出版社：", "出版社:")):
                    publisher = _strip_prefix(text, ("出版社：", "出版社:"))
            image = card.select_one("img")
            cover = ""
            if image:
                cover = _absolute(_LIBRARY_BASE, image.get("data-src") or image.get("src") or "")
            marc_no = _marc_no(href)
            is_book = bool(marc_no or call_no or publisher)
            rows.append(
                _item(
                    spec,
                    rank=len(rows) + 1,
                    title=_title(raw_title, is_book=is_book),
                    marc_no=marc_no,
                    author=author,
                    publisher=publisher,
                    call_no=call_no,
                    cover_url=cover,
                    source_url=_absolute(_LIBRARY_BASE, href),
                    # 仅含记录号或书目元数据的条目计为图书
                    item_type="book" if is_book else "article",
                    extra={"tab": spec.tab_id, "list_url": spec.more_url},
                )
            )
        parsed[spec.kind] = rows
    return parsed


def _parse_new_books(html: str, spec: HighlightGroupSpec) -> list[dict[str, Any]]:
    """解析新书快报列表页"""
    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[dict[str, Any]] = []
    for li in soup.select("ul.NUDT-list05 li"):
        link = li.select_one("h3 a[href]")
        if link is None:
            continue
        title = _clean(link.get_text(" ", strip=True))
        if not title:
            continue
        href = _absolute(_LIBRARY_BASE, link["href"])
        date_node = li.select_one(".item-date06")
        date = _clean(date_node.get_text(" ", strip=True)) if date_node else ""
        rows.append(
            _item(
                spec,
                rank=len(rows) + 1,
                title=title,
                source_url=href,
                item_type="article",
                published_at=date,
                extra={"list_url": spec.more_url},
            )
        )
    return rows


async def _fetch(url: str) -> str:
    """抓取榜单页面 HTML"""
    try:
        async with httpx.AsyncClient(timeout=OPAC_TIMEOUT_SECONDS, follow_redirects=True) as client:
            response = await client.get(url, headers=_HEADERS)
            response.raise_for_status()
            return response.text
    except (httpx.HTTPError, httpx.TimeoutException) as exc:
        raise CatalogHighlightError(f"抓取 {url} 失败：{exc}") from exc


def _sync_time() -> datetime:
    """同步时间信息"""
    return now_local_naive()


def _iso_local(value: datetime | None) -> str | None:
    """将缓存时间转换为北京时间字符串"""
    return as_local_iso(value)


async def _record_sync(
    session: AsyncSession,
    spec: HighlightGroupSpec,
    *,
    status: str,
    item_count: int,
    error: str,
) -> None:
    """按来源与类别记录单组同步状态"""
    result = await session.execute(
        select(CatalogHighlightSync).where(
            CatalogHighlightSync.source == spec.source,
            CatalogHighlightSync.kind == spec.kind,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = CatalogHighlightSync(source=spec.source, kind=spec.kind)
        session.add(row)
    row.status = status
    row.item_count = item_count
    row.error = error or None
    row.synced_at = _sync_time()
    await session.commit()


async def _replace_group(
    session: AsyncSession,
    spec: HighlightGroupSpec,
    rows: list[dict[str, Any]],
) -> None:
    """整体替换单组快照条目"""
    synced_at = _sync_time()
    try:
        await session.execute(
            delete(CatalogHighlight).where(
                CatalogHighlight.source == spec.source,
                CatalogHighlight.kind == spec.kind,
                CatalogHighlight.scope == "ALL",
            )
        )
        session.add_all([CatalogHighlight(**row, synced_at=synced_at) for row in rows])
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def sync_all(session: AsyncSession) -> list[CatalogHighlightSyncResult]:
    """同步全部热门推荐组

    Args:
        session: 会话参数

    Returns:
        处理结果
    """
    async with _sync_lock:
        official_html = ""
        official_error = ""
        try:
            official_html = await _fetch(_LIBRARY_HOME)
        except CatalogHighlightError as exc:
            official_error = str(exc)
            logger.warning("官网首页抓取失败：%s", exc)

        new_books_html = ""
        new_books_error = ""
        try:
            new_books_html = await _fetch(f"{_LIBRARY_BASE}/wjwyxs/list.htm")
        except CatalogHighlightError as exc:
            new_books_error = str(exc)
            logger.warning("新书列表抓取失败：%s", exc)

        opac_results = await asyncio.gather(
            *(_fetch(spec.url) for spec in OPAC_SPECS),
            return_exceptions=True,
        )
        opac_pages = {spec.kind: result for spec, result in zip(OPAC_SPECS, opac_results, strict=False)}

        library_groups = _parse_library_home(official_html) if official_html else {}
        results: list[CatalogHighlightSyncResult] = []

        for spec in GROUP_SPECS:
            rows: list[dict[str, Any]] = []
            error = ""
            if spec.source == "opac":
                page = opac_pages.get(spec.kind)
                if isinstance(page, BaseException):
                    error = str(page)
                elif spec.kind == "search":
                    rows = _parse_hot_searches(page, spec)
                else:
                    rows = _parse_opac_table(page, spec)
            elif spec.kind == "new_books":
                rows = _parse_new_books(new_books_html, spec) if new_books_html else []
                error = new_books_error
            else:
                rows = library_groups.get(spec.kind, [])
                error = official_error

            if not rows and not error:
                error = "页面没有解析到条目"
            if error and not rows:
                await _record_sync(session, spec, status="error", item_count=0, error=error)
                results.append(
                    CatalogHighlightSyncResult(
                        source=spec.source,
                        kind=spec.kind,
                        status="error",
                        item_count=0,
                        error=error,
                    )
                )
                continue

            try:
                await _replace_group(session, spec, rows)
                await _record_sync(session, spec, status="success", item_count=len(rows), error="")
                results.append(
                    CatalogHighlightSyncResult(
                        source=spec.source,
                        kind=spec.kind,
                        status="success",
                        item_count=len(rows),
                    )
                )
            except Exception as exc:
                logger.exception("Replace highlights failed for %s/%s", spec.source, spec.kind)
                await session.rollback()
                await _record_sync(session, spec, status="error", item_count=0, error=str(exc))
                results.append(
                    CatalogHighlightSyncResult(
                        source=spec.source,
                        kind=spec.kind,
                        status="error",
                        item_count=0,
                        error=str(exc),
                    )
                )

        success = sum(1 for item in results if item.status == "success")
        logger.info("热门推荐同步完成，%s/%s 组", success, len(results))
        return results


def _item_schema(row: CatalogHighlight) -> CatalogHighlightItem:
    """条目模型信息

    Args:
        row: 行参数

    Returns:
        处理结果
    """
    return CatalogHighlightItem(
        source=row.source,
        kind=row.kind,
        rank=row.rank,
        marc_no=row.marc_no or "",
        title=row.title,
        author=row.author or "",
        publisher=row.publisher or "",
        call_no=row.call_no or "",
        cover_url=row.cover_url or "",
        source_url=row.source_url or "",
        metric_name=row.metric_name or "",
        metric_value=row.metric_value or "",
        summary=row.summary or "",
        item_type=row.item_type or "book",
        published_at=row.published_at or "",
    )


async def load_highlights(
    session: AsyncSession,
    *,
    limit: int = 8,
    kind: str = "",
    source: str = "",
) -> CatalogHighlightsResponse:
    """按组读取当前快照并限制条目数

    Args:
        session: 会话参数
        limit: 整数结果
        kind: 文本结果
        source: 文本结果

    Returns:
        处理结果
    """
    stmt = select(CatalogHighlight)
    if kind:
        stmt = stmt.where(CatalogHighlight.kind == kind)
    if source:
        stmt = stmt.where(CatalogHighlight.source == source)
    stmt = stmt.order_by(CatalogHighlight.source, CatalogHighlight.kind, CatalogHighlight.rank)
    rows = list((await session.execute(stmt)).scalars().all())

    by_group: dict[tuple[str, str], list[CatalogHighlight]] = {}
    for row in rows:
        by_group.setdefault((row.source, row.kind), []).append(row)

    sync_rows = list((await session.execute(select(CatalogHighlightSync))).scalars().all())
    sync_times = {(row.source, row.kind): row.synced_at for row in sync_rows}

    groups: list[CatalogHighlightGroup] = []
    for spec in GROUP_SPECS:
        group_rows = by_group.get((spec.source, spec.kind), [])[:limit]
        if not group_rows:
            continue
        synced_at = sync_times.get((spec.source, spec.kind))
        groups.append(
            CatalogHighlightGroup(
                source=spec.source,
                kind=spec.kind,
                label=spec.label,
                description=spec.description,
                more_url=spec.more_url,
                synced_at=_iso_local(synced_at),
                items=[_item_schema(row) for row in group_rows],
            )
        )

    latest = max(
        (row.synced_at for row in sync_rows if row.status == "success" and row.synced_at),
        default=None,
    )
    try:
        from app.services.sync_admin_service import get_task_setting

        interval_hours = (await get_task_setting(session, "catalog_highlights"))["interval_hours"]
    except Exception:
        interval_hours = CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS
    stale = latest is None or (now_local_naive() - latest > timedelta(hours=interval_hours * 2))
    return CatalogHighlightsResponse(
        groups=groups,
        latest_synced_at=_iso_local(latest),
        stale=stale,
    )


async def load_group_items(
    session: AsyncSession,
    *,
    kind: str,
    limit: int = 5,
) -> tuple[HighlightGroupSpec, list[CatalogHighlightItem], str | None]:
    """读取对话工具使用的单组快照

    Args:
        session: 会话参数
        kind: 文本结果
        limit: 整数结果

    Returns:
        处理结果
    """
    spec = next((item for item in GROUP_SPECS if item.kind == kind), None)
    if spec is None:
        return (
            HighlightGroupSpec("", "", "", "", "", ""),
            [],
            None,
        )
    result = await session.execute(
        select(CatalogHighlight)
        .where(
            CatalogHighlight.source == spec.source,
            CatalogHighlight.kind == spec.kind,
        )
        .order_by(CatalogHighlight.rank)
        .limit(limit)
    )
    rows = list(result.scalars().all())
    sync_result = await session.execute(
        select(CatalogHighlightSync).where(
            CatalogHighlightSync.source == spec.source,
            CatalogHighlightSync.kind == spec.kind,
        )
    )
    sync_row = sync_result.scalar_one_or_none()
    return (
        spec,
        [_item_schema(row) for row in rows],
        sync_row.synced_at and _iso_local(sync_row.synced_at),
    )


async def sync_loop(session_factory) -> None:
    """按配置间隔周期同步热门推荐快照

    Args:
        session_factory: 参数值

    Returns:
        无返回结果
    """
    from app.services.sync_admin_service import configurable_sync_loop

    async def _work(_setting: dict) -> tuple[str, dict]:
        """work信息"""
        async with session_factory() as session:
            results = await sync_all(session)
        summary = {
            "groups": len(results),
            "ok": sum(1 for item in results if item.status == "success"),
            "failed": sum(1 for item in results if item.status != "success"),
            "items": sum(item.item_count for item in results),
        }
        return ("success" if summary["failed"] == 0 else "partial"), summary

    await configurable_sync_loop(session_factory, "catalog_highlights", _work, log=logger)

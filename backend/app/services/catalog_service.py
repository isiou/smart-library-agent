"""在线 OPAC 目录服务：图书检索、图书详情、馆藏位置与推荐。

数据来自 ``CATALOG_API_BASE`` 上的 ``ajax_search_adv.php`` / ``ajax_item.php``，只在
``BOOK_DATA_SOURCE=online`` 时被工具层选用（分发见 ``app/tools/common.py``）。
"""

import asyncio
import logging
import random
import re
from typing import Any

import httpx

from app.config import CATALOG_API_BASE, CATALOG_TIMEOUT


logger = logging.getLogger(__name__)

_SEARCH_URL = f"{CATALOG_API_BASE}/opac/ajax_search_adv.php"
_ITEM_URL = f"{CATALOG_API_BASE}/opac/ajax_item.php"
_REQUEST_HEADERS = {"X-Requested-With": "XMLHttpRequest"}
_PAGE_SIZE = 25

# 兜底检索前从关键词里剔除的装饰性字符。
_SIMPLIFY_RE = re.compile(r"[《》（）()\-/:：；;、。，,\.\s]+")


def _build_search_body(
    keyword: str,
    field_code: str = "",
    page_size: int = _PAGE_SIZE,
) -> dict[str, Any]:
    return {
        "searchWords": [
            {"fieldList": [{"fieldCode": field_code, "fieldValue": keyword, "$$hashKey": "5JT"}]}
        ],
        "filters": [],
        "limiter": [],
        "sortField": "relevance",
        "sortType": "desc",
        "pageSize": page_size,
        "pageCount": 1,
        "locale": "zh_CN",
        "first": True,
    }


def _build_search_body_with_year(
    keyword: str, field_code: str = "", page_size: int = _PAGE_SIZE
) -> dict[str, Any]:
    """与 `_build_search_body` **只差 `limiter` 字段**（多一个出版年段限制）。

    两者是刻意的双份：请求体形状由 OPAC 接口决定，任何其他字段的改动都必须同时改
    两处，否则带年份限制的检索与不带限制的检索会悄悄走上不同的查询语义。
    """
    return {
        "searchWords": [
            {"fieldList": [{"fieldCode": field_code, "fieldValue": keyword, "$$hashKey": "5JT"}]}
        ],
        "filters": [],
        "limiter": ["DT:2000/2026"],
        "sortField": "relevance",
        "sortType": "desc",
        "pageSize": page_size,
        "pageCount": 1,
        "locale": "zh_CN",
        "first": True,
    }


def _parse_item_html(html: str) -> list[dict[str, str]]:
    """把 ajax_item.php 返回的 HTML 表格解析成馆藏记录列表。

    返回 {callNo, barcode, location, status} 组成的列表。
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("table#item tr.whitetext, table#item tr[class*=whitetext]")
    if not rows:
        rows = soup.select("table tr")[1:]  # 兜底：跳过表头行

    items: list[dict[str, str]] = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 5:
            continue
        status_cell = cells[4]
        font = status_cell.find("font")
        status = font.get_text(strip=True) if font else status_cell.get_text(strip=True)
        items.append(
            {
                "callNo": cells[0].get_text(strip=True),
                "barcode": cells[1].get_text(strip=True),
                "location": cells[3].get_text(strip=True),
                "status": status,
            }
        )
    return items


async def _fetch_search(client: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    """发一次检索请求，返回解析后的 JSON。"""
    resp = await client.post(_SEARCH_URL, json=body, headers=_REQUEST_HEADERS, timeout=CATALOG_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    return data


async def _fetch_items(client: httpx.AsyncClient, marc_no: str) -> list[dict[str, str]]:
    """按 MARC 记录号取该书的馆藏复本。"""
    resp = await client.get(
        _ITEM_URL,
        params={"marc_no": marc_no},
        headers=_REQUEST_HEADERS,
        timeout=CATALOG_TIMEOUT,
    )
    resp.raise_for_status()
    return _parse_item_html(resp.text)


class CatalogService:
    """在线 OPAC 目录服务：图书检索、详情、馆藏位置与推荐。"""

    # ---- 多策略检索辅助 ----

    @staticmethod
    def _title_matches(title: str, keyword: str) -> bool:
        """题名里是否含有关键词（忽略大小写）。"""
        return keyword.lower() in title.lower()

    @staticmethod
    def _rank_by_title(
        items: list[dict[str, Any]], keyword: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """把结果分成题名命中（在前）与未命中两组。"""
        hits: list[dict[str, Any]] = []
        misses: list[dict[str, Any]] = []
        for item in items:
            title = item.get("title", "")
            if CatalogService._title_matches(title, keyword):
                hits.append(item)
            else:
                misses.append(item)
        return hits, misses

    @staticmethod
    async def _search_with_fallback(
        client: httpx.AsyncClient,
        keyword: str,
        page_size: int = 10,
        *,
        require_title_match: bool = False,
    ) -> list[dict[str, Any]]:
        """依次尝试多种检索策略，返回第一个非空结果。

        ``require_title_match=True`` 时只返回题名含关键词的结果（在接口返回上做后置
        过滤）；若**所有**策略的结果里都没有题名命中的，返回空列表。
        """

        simplified = _SIMPLIFY_RE.sub(" ", keyword).strip()
        strategies: list[dict[str, Any]] = [
            _build_search_body_with_year(keyword, field_code="", page_size=page_size),
            _build_search_body(keyword, field_code="", page_size=page_size),
            _build_search_body(keyword, field_code="any", page_size=page_size),
        ]
        if simplified and simplified != keyword:
            strategies.extend(
                [
                    _build_search_body_with_year(simplified, field_code="", page_size=page_size),
                    _build_search_body(simplified, field_code="", page_size=page_size),
                ]
            )
            first_word = simplified.split()[0] if simplified.split() else ""
            if first_word and len(first_word) < len(simplified):
                strategies.append(
                    _build_search_body_with_year(first_word, field_code="", page_size=page_size),
                )
                strategies.append(
                    _build_search_body(first_word, field_code="", page_size=page_size),
                )

        for i, body in enumerate(strategies):
            try:
                data = await _fetch_search(client, body)
                items: list[dict[str, Any]] = data.get("content", [])
                if items:
                    if require_title_match:
                        hits, _misses = CatalogService._rank_by_title(items, keyword)
                        if hits:
                            if i > 0:
                                logger.info(
                                    "Fallback %d with title filter for '%s': %d hits",
                                    i + 1,
                                    keyword,
                                    len(hits),
                                )
                            return hits
                        # 虽然拿到了结果，仍要继续试下一个策略：本策略没有题名命中的。
                        continue
                    if i > 0:
                        logger.info(
                            "Fallback strategy %d succeeded for '%s' (found %d results)",
                            i + 1,
                            keyword,
                            len(items),
                        )
                    return items
            except Exception as e:
                logger.warning(
                    "Fallback strategy %d failed for keyword '%s': %s",
                    i + 1,
                    keyword,
                    e,
                )
                continue

        return []

    # ---- 检索 ----

    @staticmethod
    async def search(query: str, limit: int = 10) -> str:
        """关键词检索，返回与 db 模式一致的格式化文本。"""
        async with httpx.AsyncClient() as client:
            items = await CatalogService._search_with_fallback(client, query, page_size=max(limit, 10))

        if not items:
            return f"未找到与 {query} 相关的图书"

        items = items[:limit]
        lines = []
        for b in items:
            lines.append(
                f"- 《{b['title']}》 作者: {b.get('author') or '未知'} "
                f"| ISBN: {b.get('isbn') or 'N/A'} "
                f"| 索书号: {b.get('callNo') or '未知'} "
                f"| 出版年: {b.get('pubYear') or '未知'} "
                f"| marc_no: {b.get('marcRecNo') or '未知'}"
            )
        return "\n".join(lines)

    # ---- 详情 ----

    @staticmethod
    async def get_detail(title: str) -> str:
        """完整书目信息：主记录 + 作者其他著作 + 同类图书。"""
        async with httpx.AsyncClient() as client:
            items = await CatalogService._search_with_fallback(
                client,
                title,
                page_size=20,
                require_title_match=True,
            )

        if not items:
            return f"未找到《{title}》的详细信息"

        b = items[0]
        marc_no = b.get("marcRecNo", "")

        # 取复本记录以拿到馆藏地与状态。
        holdings: list[dict[str, str]] = []
        if marc_no:
            try:
                async with httpx.AsyncClient() as client:
                    holdings = await _fetch_items(client, marc_no)
            except Exception:
                logger.warning("Failed to fetch holdings for marc_no=%s", marc_no)

        # 组装主体信息。
        loc_str = "未知"
        status_str = "未知"
        if holdings:
            h0 = holdings[0]
            loc_str = h0.get("location", "未知")
            status_str = h0.get("status", "未知")
        elif b.get("callNo"):
            loc_str = b["callNo"]

        parts: list[str] = []
        parts.append(
            f"《{b['title']}》\n"
            f"  作者: {b.get('author') or '未知'} "
            f"| 出版社: {b.get('publisher') or '未知'}\n"
            f"  ISBN: {b.get('isbn') or 'N/A'} "
            f"| 出版年: {b.get('pubYear') or '未知'}\n"
            f"  位置: {loc_str} | 状态: {status_str}\n"
            f"  来源: 在线目录"
        )

        # 同一作者的其他著作。
        author = b.get("author", "")
        if author and len(author) > 1:
            try:
                async with httpx.AsyncClient() as client:
                    author_data = await _fetch_search(
                        client,
                        _build_search_body(author, page_size=5),
                    )
                author_items = author_data.get("content", [])
                other = [i for i in author_items if i.get("title") != b.get("title")][:3]
                if other:
                    books_str = ", ".join(f"《{i['title']}》" for i in other)
                    parts.append(f"\n该作者的其他馆藏: {books_str}")
            except Exception:
                logger.warning("Author search failed for %s", author)

        # 同类图书（借 docTypeName 作为关键词检索）。
        doc_type = b.get("docTypeName", "")
        if doc_type:
            try:
                async with httpx.AsyncClient() as client:
                    cat_data = await _fetch_search(
                        client,
                        _build_search_body_with_year(doc_type, page_size=5),
                    )
                cat_items = [i for i in cat_data.get("content", []) if i.get("title") != b.get("title")][:3]
                if cat_items:
                    lines = [f"\n同类图书推荐 ({doc_type}):"]
                    for cb in cat_items:
                        lines.append(f"  - 《{cb['title']}》 作者: {cb.get('author') or '未知'}")
                    parts.append("\n".join(lines))
            except Exception:
                logger.warning("Category search failed for %s", doc_type)

        return "\n".join(parts)

    # ---- 位置 ----

    @staticmethod
    async def get_location(marc_no: str = "", title: str = "", call_no: str = "") -> str:
        """按 marc_no / 题名 / 索书号查书，返回实体馆藏地或索书号。"""
        if marc_no:
            try:
                async with httpx.AsyncClient() as client:
                    holdings = await _fetch_items(client, marc_no)

                if not holdings:
                    return f"未找到 marc_no={marc_no} 的馆藏具体位置信息"

                lines = []
                for idx, h in enumerate(holdings):
                    loc_str = h.get("location", "未知")
                    status_str = h.get("status", "未知")
                    c_no = h.get("callNo", "未知")
                    barcode = h.get("barcode", "未知")
                    lines.append(
                        f"  {idx + 1}. 索书号: {c_no} | 条码号: {barcode} "
                        f"| 馆藏地: {loc_str} | 状态: {status_str}"
                    )
                return "该书的馆藏位置如下：\n" + "\n".join(lines)
            except Exception as e:
                import logging

                logging.getLogger("app.services.catalog_service").error(
                    "Error fetching holdings for marc_no=%s: %s", marc_no, e
                )
                return f"查询馆藏位置失败 (marc_no={marc_no})"

        if not title and not call_no:
            return "必须提供 marc_no 或 title 或 call_no 进行查询"

        async with httpx.AsyncClient() as client:
            if call_no:
                body = _build_search_body(call_no, field_code="08", page_size=25)
                try:
                    res = await _fetch_search(client, body)
                    items = res.get("content", [])
                except Exception as e:
                    import logging

                    logging.getLogger("app.services.catalog_service").error(
                        "Error searching call_no=%s: %s", call_no, e
                    )
                    items = []

                if not items:
                    return f"未找到索书号为 {call_no} 的位置信息"
            else:
                items = await CatalogService._search_with_fallback(
                    client,
                    title,
                    page_size=20,
                    require_title_match=True,
                )

                if not items:
                    return f"未找到 {title} 的位置信息"

        lines = []
        for b in items[:3]:
            m_no = b.get("marcRecNo", "")
            loc_str = b.get("callNo", "未知")
            status_str = "未知"
            if m_no:
                try:
                    async with httpx.AsyncClient() as client:
                        holdings = await _fetch_items(client, m_no)
                    if holdings:
                        loc_str = holdings[0].get("location", loc_str)
                        status_str = holdings[0].get("status", status_str)
                except Exception:
                    pass
            lines.append(
                f"《{b['title']}》 索书号: {b.get('callNo') or '未知'} "
                f"| 馆藏地: {loc_str} | 状态: {status_str}"
            )
        return "\n".join(lines)

    # ---- 推荐 ----

    @staticmethod
    async def recommend(preferences: str = "") -> str:
        """按偏好关键词并发检索 OPAC 并给出推荐。"""
        keywords = _extract_keywords(preferences)

        async with httpx.AsyncClient() as client:
            if not keywords:
                # 没有偏好时用宽泛关键词取新书。
                items = await CatalogService._search_with_fallback(client, "图", page_size=8)
                if not items:
                    return "暂时没有图书推荐数据"
                return _format_online_books(items[:8])

            # 每个关键词并发检索。
            tasks = [CatalogService._search_with_fallback(client, kw, page_size=6) for kw in keywords]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        # 合并、去重后打乱，避免每次推荐顺序都一样。
        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        for r in results:
            if isinstance(r, BaseException):
                logger.warning("Recommend keyword search failed: %s", r)
                continue
            for item in r:
                key = item.get("marcRecNo") or item.get("title", "")
                if key not in seen:
                    seen.add(key)
                    merged.append(item)

        random.shuffle(merged)
        picked = merged[:8]
        if not picked:
            return "没有找到匹配的图书推荐"
        return _format_online_books(picked)


def _extract_keywords(preferences: str) -> list[str]:
    """把偏好字符串拆成关键词列表。"""
    pref = (preferences or "").strip()
    if not pref:
        return []
    parts = [
        p.strip()
        for p in pref.replace("、", ",").replace("，", ",").replace("和", ",").split(",")
        if p.strip()
    ]
    return parts[:5]  # 最多 5 个并发检索


def _format_online_books(items: list[dict[str, Any]]) -> str:
    lines = []
    for b in items:
        lines.append(
            f"- 《{b['title']}》 作者: {b.get('author') or '未知'} "
            f"| 出版年: {b.get('pubYear') or '未知'} "
            f"| 出版社: {b.get('publisher') or '未知'}\n"
            f"  索书号: {b.get('callNo') or '未知'} | marc_no: {b.get('marcRecNo') or '未知'} | 来源: 在线目录"
        )
    return "\n".join(lines)

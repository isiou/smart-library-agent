"""在线 OPAC 目录检索与馆藏解析服务"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from app.config import OPAC_BASE_URL, OPAC_TIMEOUT_SECONDS
from app.services.catalog_fields import (
    is_marc_query,
    normalize_search_field,
    normalize_sort_field,
    normalize_sort_type,
    opac_field_code,
)
from app.services.catalog_models import (
    CatalogBook,
    CatalogFacet,
    CatalogFacetItem,
    CatalogHolding,
    CatalogSearchResult,
)


logger = logging.getLogger(__name__)

_SEARCH_URL = f"{OPAC_BASE_URL.rstrip('/')}/opac/ajax_search_adv.php"
_ITEM_PAGE_URL = f"{OPAC_BASE_URL.rstrip('/')}/opac/item.php"
_ITEM_HOLDINGS_URL = f"{OPAC_BASE_URL.rstrip('/')}/opac/ajax_item.php"
_REQUEST_HEADERS = {
    "User-Agent": "AI-Library/0.1 (OPAC catalog adapter)",
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
}
_MAX_PAGE_SIZE = 50

_TITLE_DECORATION = str.maketrans("", "", "《》〈〉「」『』()（）[]【】 \t\u3000")
_PUB_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


class CatalogError(RuntimeError):
    """目录不可用或响应无效"""


class CatalogInputError(CatalogError):
    """检索参数不满足 OPAC 约束"""


class CatalogUnavailableError(CatalogError):
    """网络超时或 OPAC 服务端错误"""


def _clean(text: Any) -> str:
    """折叠文本中的空白字符"""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _int(value: Any, default: int = 0) -> int:
    """整数信息"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _normalize_title(value: str) -> str:
    """归一化标题信息"""
    return _clean(value).translate(_TITLE_DECORATION).strip().lower()


def _title_matches(candidate: str, query: str) -> bool:
    """判断题名是否命中查询"""
    left = _normalize_title(candidate)
    right = _normalize_title(query)
    if not left or not right:
        return False
    if left == right:
        return True
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    return len(shorter) >= 2 and longer.startswith(shorter)


def _build_search_body(
    keyword: str,
    *,
    field: str,
    page: int,
    page_size: int,
    sort_field: str,
    sort_type: str,
    filters: list[dict[str, Any]],
) -> dict[str, Any]:
    """组装高级检索请求体"""
    return {
        "searchWords": [
            {
                "fieldList": [
                    {
                        "fieldCode": opac_field_code(field),
                        "fieldValue": keyword,
                    }
                ]
            }
        ],
        "filters": filters,
        "unionFilters": [],
        "limiter": [],
        "sortField": normalize_sort_field(sort_field),
        "sortType": normalize_sort_type(sort_type),
        "pageSize": max(1, min(page_size, _MAX_PAGE_SIZE)),
        "pageCount": max(1, page),
        "locale": "zh_CN",
        "first": page <= 1,
    }


def _parse_search_items(raw_items: Any) -> list[CatalogBook]:
    """解析检索结果条目"""
    items: list[CatalogBook] = []
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        marc_no = str(raw.get("marcRecNo") or "").strip()
        if marc_no.isdigit():
            marc_no = marc_no.zfill(10)
        if not marc_no:
            continue
        title = _clean(raw.get("title"))
        if not title:
            continue
        items.append(
            CatalogBook(
                id=marc_no,
                marc_no=marc_no,
                title=title,
                author=_clean(raw.get("author")),
                publisher=_clean(raw.get("publisher")),
                pub_year=_clean(raw.get("pubYear")),
                isbn=_clean(raw.get("isbn")),
                call_no=_clean(raw.get("callNo")),
                doc_type=_clean(raw.get("docTypeName")),
                source_url=f"{OPAC_BASE_URL.rstrip('/')}/opac/item.php?marc_no={quote(marc_no)}",
            )
        )
    return items


def _parse_facets(raw_facets: Any) -> list[CatalogFacet]:
    """解析分面筛选列表"""
    facets: list[CatalogFacet] = []
    for raw in raw_facets or []:
        if not isinstance(raw, dict):
            continue
        facet_id = _clean(raw.get("id"))
        if not facet_id:
            continue
        values = [
            CatalogFacetItem(
                code=_clean(item.get("code")),
                name=_clean(item.get("name")),
                count=_int(item.get("count")),
            )
            for item in (raw.get("facetList") or [])
            if isinstance(item, dict) and _clean(item.get("code"))
        ]
        facets.append(
            CatalogFacet(
                id=facet_id,
                label=_clean(raw.get("label")),
                items=values,
            )
        )
    return facets


def _parse_pub(value: str) -> tuple[str, str]:
    """从出版信息中拆分出版社与出版年"""
    text = _clean(value).rstrip(",，")
    if not text:
        return "", ""
    match = re.match(
        r"^(?P<place>[^:：]+)[:：](?P<publisher>.+?)(?:[,，]\s*(?P<year>[^,，]+))?$",
        text,
    )
    if match:
        publisher = _clean(match.group("publisher"))
        year = _clean(match.group("year"))
        if year:
            return publisher, year
        year_match = _PUB_YEAR_RE.search(publisher)
        if year_match:
            return _clean(publisher[: year_match.start()]), year_match.group(1)
        return publisher, ""
    year_match = _PUB_YEAR_RE.search(text)
    if year_match:
        return _clean(text[: year_match.start()].rstrip(",，")), year_match.group(1)
    return text, ""


def _parse_holdings(html: str) -> list[CatalogHolding]:
    """解析在线馆藏表格"""
    soup = BeautifulSoup(html or "", "html.parser")
    holdings: list[CatalogHolding] = []
    for row in soup.select("table#item tr"):
        classes = row.get("class") or []
        if isinstance(classes, str):
            classes = [classes]
        if "whitetext" not in classes:
            continue
        cells = row.find_all("td")
        if len(cells) < 5:
            continue

        call_no = _clean(cells[0].get_text(" ", strip=True))
        barcode = _clean(cells[1].get_text(" ", strip=True))
        volume = _clean(cells[2].get_text(" ", strip=True))
        location_cell = cells[3]
        location = _clean(location_cell.get("title"))
        location_text = _clean(location_cell.get_text(" ", strip=True))
        shelf = location_text
        if location and location_text.startswith(location):
            shelf = location_text[len(location) :].strip(" ·")

        status_cell = cells[4]
        status_tag = status_cell.find("font")
        status = _clean((status_tag or status_cell).get_text(" ", strip=True))
        return_location = _clean(cells[5].get_text(" ", strip=True)) if len(cells) > 5 else ""

        if not any((call_no, barcode, location, status)):
            continue
        holdings.append(
            CatalogHolding(
                call_no=call_no,
                barcode=barcode,
                volume=volume,
                location=location,
                shelf=shelf,
                status=status,
                return_location=return_location,
            )
        )
    return holdings


def _parse_item_page(html: str, marc_no: str) -> CatalogBook | None:
    """解析书目字段与题名"""
    soup = BeautifulSoup(html or "", "html.parser")
    page_text = _clean(soup.get_text(" ", strip=True))

    fields: dict[str, str] = {}
    for dl in soup.select("dl.booklist"):
        dt = dl.find("dt")
        dd = dl.find("dd")
        if not dt or not dd:
            continue
        label = _clean(dt.get_text(" ", strip=True)).rstrip(":：")
        value = _clean(dd.get_text(" ", strip=True))
        if label and value:
            fields[label] = value

    title_resp = fields.get("题名/责任者", "")
    script_title = re.search(r'document\.title\s*=\s*["\']([^"\']+)["\']', html or "")
    title = _clean(script_title.group(1)) if script_title else ""
    responsible = ""
    if title_resp:
        if "/" in title_resp:
            title_part, responsible = title_resp.split("/", 1)
            title = title or _clean(title_part)
            responsible = _clean(responsible)
        elif not title:
            title = title_resp
    if not title:
        return None

    if not responsible:
        responsible = fields.get("团体责任者") or fields.get("个人责任者") or fields.get("责任者") or ""

    publisher, pub_year = _parse_pub(fields.get("出版发行项", ""))
    isbn = _clean(fields.get("ISBN及定价", "").split("/", 1)[0])
    class_no = _clean(fields.get("中图法分类号", "").split()[0] if fields.get("中图法分类号") else "")
    doc_type_match = re.search(r"文献类型[：:]\s*([^\s]+)", page_text)
    doc_type = _clean(doc_type_match.group(1)) if doc_type_match else ""
    description = fields.get("提要文摘附注") or fields.get("内容提要") or fields.get("摘要") or ""
    call_no = ""
    # 索书号优先取书目字段，馆藏表返回时覆盖
    for label in ("索书号", "索书号(中图法)"):
        if fields.get(label):
            call_no = _clean(fields[label])
            break

    return CatalogBook(
        id=marc_no,
        marc_no=marc_no,
        title=title,
        author=responsible,
        publisher=publisher,
        pub_year=pub_year,
        isbn=isbn,
        call_no=call_no,
        category=class_no,
        doc_type=doc_type,
        description=_clean(description),
        series=_clean(fields.get("丛编项")),
        physical=_clean(fields.get("载体形态项")),
        subjects=_clean(fields.get("学科主题")),
        source_url=f"{OPAC_BASE_URL.rstrip('/')}/opac/item.php?marc_no={quote(marc_no)}",
    )


def _attach_holdings(book: CatalogBook, holdings: list[CatalogHolding]) -> CatalogBook:
    """将馆藏附到书目并推导状态与架位"""
    book.holdings = holdings
    book.total_holdings = len(holdings)
    book.available_holdings = sum(1 for item in holdings if "可借" in (item.status or ""))
    book.status = holdings[0].status if holdings else ""
    if not book.call_no and holdings:
        book.call_no = holdings[0].call_no
    first = holdings[0] if holdings else None
    if first:
        book.shelf_address = " ".join(part for part in (first.location, first.shelf) if part).strip()
    elif book.call_no:
        book.shelf_address = f"按索书号 {book.call_no} 排架"
    return book


async def _request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    """发起 OPAC 请求并收敛传输错误"""
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.TimeoutException as exc:
        raise CatalogUnavailableError("在线目录请求超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise CatalogUnavailableError("在线目录暂时不可用，请稍后重试") from exc

    if response.status_code >= 500:
        logger.warning("OPAC %s %s 返回 %s", method, url, response.status_code)
        raise CatalogUnavailableError("在线目录暂时不可用，请稍后重试")
    if response.status_code >= 400:
        logger.warning("OPAC %s %s 返回 %s", method, url, response.status_code)
        raise CatalogError("在线目录拒绝了本次请求")
    return response


def _parse_search_response(data: Any, page: int, page_size: int) -> CatalogSearchResult:
    """校验检索响应并收敛应用层错误"""
    if not isinstance(data, dict):
        raise CatalogUnavailableError("在线目录返回了无法识别的响应")
    if data.get("err"):
        message = _clean(data.get("errMsg")) or "在线目录检索失败"
        raise CatalogError(message.replace("检索失败，", "在线目录检索失败：", 1))
    return CatalogSearchResult(
        items=_parse_search_items(data.get("content")),
        total=_int(data.get("total")),
        page=page,
        size=page_size,
        facets=_parse_facets(data.get("facetsList")),
    )


class CatalogService:
    """在线 OPAC 目录服务"""

    @staticmethod
    async def search_books(
        keyword: str,
        *,
        field: str = "any",
        page: int = 1,
        page_size: int = 20,
        sort_field: str = "relevance",
        sort_type: str = "desc",
        category: str = "",
    ) -> CatalogSearchResult:
        """检索在线书目

        Args:
            keyword: 文本结果
            field: 文本结果
            page: 整数结果
            page_size: 整数结果
            sort_field: 文本结果
            sort_type: 文本结果
            category: 文本结果

        Returns:
            处理结果

        Raises:
            CatalogInputError: 异常情形
            CatalogUnavailableError: 异常情形
        """
        query = (keyword or "").strip()
        if not query:
            raise CatalogInputError("请输入检索词")

        normalized_field = normalize_search_field(field)
        page = max(1, page)
        page_size = max(1, min(page_size, _MAX_PAGE_SIZE))

        if normalized_field == "marc_no" or (normalized_field == "any" and is_marc_query(query)):
            if not query.isdigit():
                raise CatalogInputError("书目记录号应为数字")
            detail = await CatalogService.get_detail(query)
            items = [detail] if detail else []
            return CatalogSearchResult(items=items, total=len(items), page=1, size=page_size)

        value = query.upper() if normalized_field in {"call_no", "classification"} else query
        filters = []
        clean_category = (category or "").strip()
        if clean_category:
            filters.append({"fieldName": "clsNoFacet", "values": [clean_category]})

        body = _build_search_body(
            value,
            field=normalized_field,
            page=page,
            page_size=page_size,
            sort_field=sort_field,
            sort_type=sort_type,
            filters=filters,
        )
        async with httpx.AsyncClient(timeout=OPAC_TIMEOUT_SECONDS) as client:
            response = await _request(
                client,
                "POST",
                _SEARCH_URL,
                json=body,
                headers=_REQUEST_HEADERS,
            )
        text = response.text
        if not text.strip():
            raise CatalogUnavailableError("在线目录没有返回检索数据")
        try:
            data = response.json()
        except ValueError as exc:
            raise CatalogUnavailableError("在线目录返回了无法解析的检索结果") from exc
        return _parse_search_response(data, page, page_size)

    @staticmethod
    async def get_holdings(marc_no: str) -> list[CatalogHolding]:
        """按记录号查询馆藏复本

        Args:
            marc_no: 文本结果

        Returns:
            处理结果

        Raises:
            CatalogInputError: 异常情形
            CatalogUnavailableError: 异常情形
        """
        key = (marc_no or "").strip()
        if not key:
            raise CatalogInputError("请提供书目记录号")
        async with httpx.AsyncClient(timeout=OPAC_TIMEOUT_SECONDS) as client:
            response = await _request(
                client,
                "GET",
                _ITEM_HOLDINGS_URL,
                params={"marc_no": key},
                headers=_REQUEST_HEADERS,
            )
        if not response.text.strip():
            raise CatalogUnavailableError("在线目录没有返回馆藏数据")
        return _parse_holdings(response.text)

    @staticmethod
    async def get_detail(marc_no: str) -> CatalogBook | None:
        """按记录号查询完整书目与馆藏

        Args:
            marc_no: 文本结果

        Returns:
            处理结果

        Raises:
            CatalogInputError: 异常情形
            page_response: 异常情形
            CatalogUnavailableError: 异常情形
        """
        key = (marc_no or "").strip()
        if not key:
            raise CatalogInputError("请提供书目记录号")

        async with httpx.AsyncClient(timeout=OPAC_TIMEOUT_SECONDS) as client:
            page_response, holdings_response = await asyncio.gather(
                _request(
                    client,
                    "GET",
                    _ITEM_PAGE_URL,
                    params={"marc_no": key},
                    headers=_REQUEST_HEADERS,
                ),
                _request(
                    client,
                    "GET",
                    _ITEM_HOLDINGS_URL,
                    params={"marc_no": key},
                    headers=_REQUEST_HEADERS,
                ),
                return_exceptions=True,
            )

        if isinstance(page_response, BaseException):
            raise page_response
        if not page_response.text.strip():
            raise CatalogUnavailableError("在线目录没有返回书目数据")
        book = _parse_item_page(page_response.text, key)
        if book is None:
            return None

        if isinstance(holdings_response, BaseException):
            logger.warning("书目记录号 %s 的 OPAC 馆藏查询失败：%s", key, holdings_response)
            holdings = _parse_holdings(page_response.text)
        else:
            holdings = _parse_holdings(holdings_response.text)
            if not holdings:
                holdings = _parse_holdings(page_response.text)
        return _attach_holdings(book, holdings)

    @staticmethod
    async def find_detail(title: str) -> CatalogBook | None:
        """按题名匹配并查询书目详情

        Args:
            title: 文本结果

        Returns:
            处理结果

        Raises:
            CatalogInputError: 异常情形
        """
        query = (title or "").strip()
        if not query:
            raise CatalogInputError("请提供书名")
        result = await CatalogService.search_books(query, field="title", page_size=20)
        candidates = result.items
        if not candidates:
            result = await CatalogService.search_books(query, field="any", page_size=20)
            candidates = result.items
        best = next((item for item in candidates if _title_matches(item.title, query)), None)
        if best is None:
            return None
        return await CatalogService.get_detail(best.marc_no)

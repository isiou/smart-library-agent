"""架位查询工具：按索书号、书目记录号或书名查馆藏位置与借阅状态。"""

from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import (
    format_location,
    identifier_conditions,
    is_online_mode,
    keyword_conditions,
    publish_books_card,
    status_label,
)


_MAX_MATCHES = 3

_LOCATION_CARD_NOTE = "\n\n（以上馆藏位置已由界面以卡片呈现，回答中直接说明结论即可，不要逐条复述复本。）"


def _online_holding_lines(title: str, marc_no: str, holdings: list, call_no: str = "") -> list[str]:
    if not holdings:
        fallback = f"，按索书号 {call_no} 排架" if call_no else ""
        return [f"《{title}》（marc_no {marc_no}）暂无在线复本记录{fallback}"]
    lines = [f"《{title}》（marc_no {marc_no}）的在线馆藏："]
    for index, holding in enumerate(holdings[:_MAX_MATCHES], 1):
        place = holding.location or "馆藏地未知"
        if holding.shelf:
            place = f"{place} {holding.shelf}"
        line = (
            f"  {index}. {place} | 状态: {holding.status or '未知'}"
            f" | 索书号: {holding.call_no or call_no or '未知'}"
        )
        if holding.barcode:
            line += f" | 条码号: {holding.barcode}"
        lines.append(line)
    if len(holdings) > _MAX_MATCHES:
        lines.append(f"  其余 {len(holdings) - _MAX_MATCHES} 条复本可在详情中查看")
    return lines


def _holding_entry(holding) -> dict:
    return {
        "location": holding.location or None,
        "shelf": holding.shelf or None,
        "status": holding.status or None,
        "call_no": holding.call_no or None,
        "barcode": holding.barcode or None,
    }


def _online_card_item(book, holdings: list, call_no: str = "") -> dict:
    first = next((holding for holding in holdings if holding.location or holding.shelf), None)
    place = ""
    if first is not None:
        place = " ".join(part for part in (first.location, first.shelf) if part)
    return {
        "book_id": None,
        "marc_no": book.marc_no or None,
        "title": book.title,
        "author": book.author or None,
        "category": book.category or None,
        "call_no": book.call_no or call_no or None,
        "year": book.pub_year or None,
        "publisher": book.publisher or None,
        "status": None,
        "location": place or None,
        "source": "opac",
        "holdings": [_holding_entry(holding) for holding in holdings[:_MAX_MATCHES]],
        "holdings_total": len(holdings),
    }


async def _online_location(marc_no: str, title: str, call_no: str) -> tuple[str, list[dict]]:
    from app.services.catalog_service import CatalogError, CatalogService

    try:
        if marc_no:
            detail = await CatalogService.get_detail(marc_no)
            if detail is not None:
                text = "\n".join(
                    _online_holding_lines(detail.title, detail.marc_no, detail.holdings, detail.call_no)
                )
                return text, [_online_card_item(detail, detail.holdings, detail.call_no)]
            if not title and not call_no:
                return f"未找到 marc_no={marc_no} 的在线馆藏", []

        # 索书号优先于书名；OPAC 的索书号字段区分大小写，必须先转大写。
        if call_no:
            result = await CatalogService.search_books(
                call_no.upper(),
                field="call_no",
                page_size=_MAX_MATCHES,
            )
            candidates = result.items
        else:
            result = await CatalogService.search_books(
                title,
                field="title",
                page_size=_MAX_MATCHES,
            )
            candidates = result.items

        if not candidates:
            asked = call_no or title or marc_no
            return f"未找到「{asked}」的在线馆藏位置", []
        if not call_no and title:
            # 题名检索会返回相关结果；只保留题名确实匹配的前几条，避免把同主题
            # 的其他书当成用户问的那一本。多个关键词按 AND 判断，与检索语义一致。
            terms = [term.lower() for term in title.split() if term]
            candidates = [
                item for item in candidates if terms and all(term in item.title.lower() for term in terms)
            ]
            if not candidates:
                return f"未找到《{title}》的在线馆藏位置", []

        lines: list[str] = []
        items: list[dict] = []
        for item in candidates[:_MAX_MATCHES]:
            try:
                holdings = await CatalogService.get_holdings(item.marc_no)
            except CatalogError:
                holdings = []
            lines.extend(_online_holding_lines(item.title, item.marc_no, holdings, item.call_no))
            items.append(_online_card_item(item, holdings, item.call_no))
        return "\n".join(lines), items
    except CatalogError as exc:
        return str(exc), []


@tool
async def get_book_location(marc_no: str = "", title: str = "", call_no: str = "") -> str:
    """用途：查询图书的馆藏位置与借阅状态。
    适用：用户询问某本书在哪里、是否在架，或已给出索书号 / 书目记录号。
    不适用：查书目详情或推荐用 get_book_detail 或 recommend_books。
    参数：call_no 为索书号；marc_no 为书目记录号；title 为书名（空格分隔多个关键词）。至少提供一项。
    匹配顺序：优先 marc_no 或 call_no，缺少编号时才用 title；两者不可混用。
    返回：各复本的位置（无独立架位时给出「按索书号排架」）与借阅状态。
    边界：在线模式返回 OPAC 实时复本状态；不执行预约、委托或借阅操作。
    """
    marc_no = (marc_no or "").strip()
    title = (title or "").strip()
    call_no = (call_no or "").strip()
    if not marc_no and not title and not call_no:
        return "请提供 marc_no 或 call_no 或 title 参数"

    if is_online_mode():
        text, items = await _online_location(marc_no, title, call_no)
        if publish_books_card("location", items):
            text += _LOCATION_CARD_NOTE
        return text

    async with async_session() as session:
        books = []
        used_identifier = False

        # 编号优先：它们是精确匹配，不受书名标点带来的匹配不稳问题影响。
        conditions = identifier_conditions(marc_no, call_no)
        if conditions:
            used_identifier = True
            result = await session.execute(
                select(Book).options(joinedload(Book.location)).where(or_(*conditions)).limit(_MAX_MATCHES)
            )
            books = result.unique().scalars().all()

        # 编号没命中时退回书名匹配而不是直接失败 —— 调用方给出的编号可能有细微出入。
        fell_back = False
        if not books and title:
            fell_back = used_identifier
            conditions = keyword_conditions((Book.title,), title)
            result = await session.execute(
                select(Book).options(joinedload(Book.location)).where(*conditions).limit(_MAX_MATCHES)
            )
            books = result.unique().scalars().all()

    if not books:
        asked = "、".join(x for x in (marc_no and "marc_no", call_no and "call_no") if x)
        if asked and not title:
            return f"未找到 {asked} 对应的馆藏。请核对编号，或改用书名查询。"
        return f"未找到「{title or asked}」的位置信息"

    header = ""
    if fell_back:
        header = "（编号未命中，以下为书名匹配结果）\n"

    lines = [
        f"《{b.title}》（索书号 {b.call_no or 'N/A'}，状态 {status_label(b.status)}）"
        f"位于 {format_location(b.location, b.call_no)}"
        for b in books
    ]
    items = [
        {
            "book_id": b.id,
            "marc_no": b.marc_no or None,
            "title": b.title,
            "author": b.author or None,
            "category": b.category or None,
            "call_no": b.call_no or None,
            "year": None,
            "publisher": b.publisher or None,
            "status": status_label(b.status),
            "location": format_location(b.location, b.call_no),
            "source": "db",
            "holdings": [],
            "holdings_total": 0,
        }
        for b in books
    ]
    text = header + "\n".join(lines)
    if publish_books_card("location", items):
        text += _LOCATION_CARD_NOTE
    return text


book_location_tool = get_book_location

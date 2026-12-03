"""架位查询工具"""

from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.arguments import clean_text, tool_guard
from app.tools.common import (
    format_location,
    identifier_conditions,
    is_online_mode,
    keyword_conditions,
    local_card_items,
    publish_books_card,
    status_label,
)


_MAX_MATCHES = 3

_LOCATION_CARD_NOTE = (
    "\n\n（以上馆藏位置已由界面以卡片呈现，回答中直接说明结论即可，不要逐条复述复本。）"
)


def _online_holding_lines(
    title: str, marc_no: str, holdings: list, call_no: str = ""
) -> list[str]:
    """将在线复本馆藏格式化为行列表"""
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
    """将单条复本转换为卡片字段"""
    return {
        "location": holding.location or None,
        "shelf": holding.shelf or None,
        "status": holding.status or None,
        "call_no": holding.call_no or None,
        "barcode": holding.barcode or None,
    }


def _online_card_item(book, holdings: list, call_no: str = "") -> dict:
    """构造在线书目的位置卡片"""
    first = next(
        (holding for holding in holdings if holding.location or holding.shelf), None
    )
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


async def _online_location(
    marc_no: str, title: str, call_no: str
) -> tuple[str, list[dict]]:
    """按编号或书名查询在线馆藏位置"""
    from app.services.catalog_service import CatalogError, CatalogService

    try:
        if marc_no:
            detail = await CatalogService.get_detail(marc_no)
            if detail is not None:
                text = "\n".join(
                    _online_holding_lines(
                        detail.title, detail.marc_no, detail.holdings, detail.call_no
                    )
                )
                return text, [
                    _online_card_item(detail, detail.holdings, detail.call_no)
                ]
            if not title and not call_no:
                return f"未找到 marc_no={marc_no} 的在线馆藏", []

        # 索书号优先且须转为大写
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
            # 题名匹配仅保留吻合条目
            terms = [term.lower() for term in title.split() if term]
            candidates = [
                item
                for item in candidates
                if terms and all(term in item.title.lower() for term in terms)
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
            lines.extend(
                _online_holding_lines(item.title, item.marc_no, holdings, item.call_no)
            )
            items.append(_online_card_item(item, holdings, item.call_no))
        return "\n".join(lines), items
    except CatalogError as exc:
        return str(exc), []


@tool
@tool_guard("馆藏位置查询暂时不可用，请稍后重试。")
async def get_book_location(
    marc_no: str = "", call_no: str = "", title: str = ""
) -> str:
    """
    工具作用：查询图书各复本的馆藏位置与借阅状态。
    使用条件：读者询问某本书在哪里、是否在架，或已给出索书号、书目记录号时调用。查书目详情或推荐时改用 `get_book_detail` 或 `recommend_books`。
    参数与可选：`marc_no` 为书目记录号，优先使用；`call_no` 为索书号，次之；`title` 为书名，最后使用，多个关键词用空格分隔。三者至少提供一项。
    返回值：返回各复本的位置与借阅状态。没有独立架位时，返回“按索书号排架”。
    失败与边界：在线模式返回 OPAC 实时复本状态；不执行预约、委托或借阅操作，不承诺本地可借数量。
    Args:
        marc_no: MARC 记录号
        call_no: 索书号
        title: 标题
    """
    marc_no = clean_text(marc_no)
    title = clean_text(title)
    call_no = clean_text(call_no)
    if not marc_no and not title and not call_no:
        return "参数错误：请提供书目记录号、索书号或书名。"

    if is_online_mode():
        text, items = await _online_location(marc_no, title, call_no)
        if publish_books_card("location", items):
            text += _LOCATION_CARD_NOTE
        return text

    async with async_session() as session:
        books = []
        used_identifier = False

        # 编号匹配优先于书名匹配
        conditions = identifier_conditions(marc_no, call_no)
        if conditions:
            used_identifier = True
            result = await session.execute(
                select(Book)
                .options(joinedload(Book.location))
                .where(or_(*conditions))
                .limit(_MAX_MATCHES)
            )
            books = result.unique().scalars().all()

        # 编号未命中时回退书名匹配
        fell_back = False
        if not books and title:
            fell_back = used_identifier
            conditions = keyword_conditions((Book.title,), title)
            result = await session.execute(
                select(Book)
                .options(joinedload(Book.location))
                .where(*conditions)
                .limit(_MAX_MATCHES)
            )
            books = result.unique().scalars().all()

    if not books:
        asked = "、".join(
            x for x in (marc_no and "marc_no", call_no and "call_no") if x
        )
        if asked and not title:
            return f"未找到 {asked} 对应的馆藏。请核对编号，或改用书名查询。"
        return f"未找到“{title or asked}”的位置信息。请核对书名或编号。"

    header = ""
    if fell_back:
        header = "（编号未命中，以下为书名匹配结果）\n"

    lines = [
        f"《{b.title}》（索书号 {b.call_no or 'N/A'}，状态 {status_label(b.status)}）"
        f"位于 {format_location(b.location, b.call_no)}"
        for b in books
    ]
    items = local_card_items(books)
    text = header + "\n".join(lines)
    if publish_books_card("location", items):
        text += _LOCATION_CARD_NOTE
    return text

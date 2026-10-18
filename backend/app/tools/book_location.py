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
    status_label,
)


_MAX_MATCHES = 3


@tool
async def get_book_location(marc_no: str = "", title: str = "", call_no: str = "") -> str:
    """
    用途：查询图书的馆藏位置与借阅状态。
    适用场景：用户询问某本书在哪里、是否在架，或已知索书号/书目记录号。
    参数：call_no 为索书号；marc_no 为书目记录号；title 为书名（可用空格分隔多个关键词）。至少提供一项。
    匹配顺序：优先使用已知的 marc_no 或 call_no；只有缺少编号时才用 title。不要混淆 marc_no 与 call_no。
    """
    marc_no = (marc_no or "").strip()
    title = (title or "").strip()
    call_no = (call_no or "").strip()
    if not marc_no and not title and not call_no:
        return "请提供 marc_no 或 call_no 或 title 参数"

    if is_online_mode():
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_location(marc_no=marc_no, title=title, call_no=call_no)

    async with async_session() as session:
        books = []
        used_identifier = False

        # Identifiers first: they are exact and immune to the punctuation problems
        # that make title matching unreliable.
        conditions = identifier_conditions(marc_no, call_no)
        if conditions:
            used_identifier = True
            result = await session.execute(
                select(Book).options(joinedload(Book.location)).where(or_(*conditions)).limit(_MAX_MATCHES)
            )
            books = result.unique().scalars().all()

        # Fall back to the title when the identifier did not match, rather than
        # failing outright — the caller may have quoted a slightly wrong number.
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
    return header + "\n".join(lines)


book_location_tool = get_book_location

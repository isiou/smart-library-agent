from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import (
    format_location,
    identifier_conditions,
    is_online_mode,
    like_pattern,
)


_MAX_MATCHES = 3


@tool
async def get_book_location(marc_no: str = "", title: str = "", call_no: str = "") -> str:
    """
    查询指定图书在图书馆中具体物理书架位置与在架借阅状态。

    参数：
    call_no: 索书号，如 I247.55/286 等，如果在上下文获取到或者用户明确提供，则使用此参数。注意需准确区分 marc_no 和 call_no。
    marc_no: 图书系统编号（书目记录号），唯一标识一本图书。在查询过程中若上下文有待查图书的 marc_no 时务必优先使用 marc_no 参数进行查询。
    title: 图书书名，查询精度较低，仅当无 marc_no 且无 call_no 时使用。

    重要指令：由于书名常自带奇特标点（如《三体.Ⅲ》），单用 title 极易查无此书，故优先使用 call_no 和 marc_no 进行查询。
    两种书目模式下 marc_no 与 call_no 均可用。
    """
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
            result = await session.execute(
                select(Book)
                .options(joinedload(Book.location))
                .where(Book.title.like(like_pattern(title), escape="\\"))
                .limit(_MAX_MATCHES)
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
        f"《{b.title}》（索书号 {b.call_no or 'N/A'}）位于 {format_location(b.location, b.call_no)}"
        for b in books
    ]
    return header + "\n".join(lines)


book_location_tool = get_book_location

from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.config import BOOK_DATA_SOURCE, escape_like
from app.database.models import Book
from app.database.session import async_session


@tool
async def get_book_location(
    marc_no: str = "", title: str = "", call_no: str = ""
) -> str:
    """
    查询指定图书在图书馆中具体物理书架位置与在架借阅状态。

    参数：
    call_no: 索书号，如 I247.55/286 等，如果在上下文获取到或者用户明确提供，则使用此参数。注意需准确区分 marc_no 和 call_no。
    marc_no: 图书系统编号，唯一标识一本图书。在查询过程中若上下文有待查图书的 marc_no 时务必优先使用 marc_no 参数进行查询。
    title: 图书书名，查询精度较低，仅当无 marc_no 且无 call_no 时使用。

    重要指令：由于书名常自带奇特标点（如《三体.Ⅲ》），单用 title 极易查无此书，故优先使用 call_no 和 marc_no 进行查询。
    """

    if not marc_no and not title and not call_no:
        return "请提供 marc_no 或 call_no 或 title 参数"

    # 在线查询
    if BOOK_DATA_SOURCE == "online":
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_location(
            marc_no=marc_no, title=title, call_no=call_no
        )

    # 本地查询
    if not title:
        return "使用本地数据库时必须提供 title 参数"

    async with async_session() as session:
        stmt = (
            select(Book)
            .options(joinedload(Book.location))
            .where(Book.title.like(f"%{escape_like(title)}%", escape="\\"))
            .limit(3)
        )
        result = await session.execute(stmt)
        books = result.unique().scalars().all()
        if not books:
            return f"未找到「{title}」的位置信息"
        lines = []
        for b in books:
            if b.location:
                lines.append(
                    f"《{b.title}》位于 {b.location.floor}F {b.location.section}区 {b.location.shelf}号书架 ({b.location.description or ''})"
                )
            else:
                lines.append(f"《{b.title}》位置信息未录入")
        return "\n".join(lines)


book_location_tool = get_book_location

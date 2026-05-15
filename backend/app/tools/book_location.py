from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.config import BOOK_DATA_SOURCE, escape_like
from app.database.models import Book
from app.database.session import async_session

@tool
async def get_book_location(title: str) -> str:
    """查询图书在图书馆中的具体物理位置。参数 title 为书名。"""

    if BOOK_DATA_SOURCE == "online":
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_location(title)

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
            return f"未找到「{title}」的位置信息。"
        lines = []
        for b in books:
            if b.location:
                lines.append(
                    f"《{b.title}》位于 {b.location.floor}F {b.location.section}区 {b.location.shelf}号书架 ({b.location.description or ''})"
                )
            else:
                lines.append(f"《{b.title}》位置信息未录入。")
        return "\n".join(lines)


book_location_tool = get_book_location

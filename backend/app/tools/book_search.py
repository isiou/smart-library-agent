from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.config import BOOK_DATA_SOURCE, escape_like
from app.database.models import Book
from app.database.session import async_session


@tool
async def search_books(query: str) -> str:
    """
    搜索图书馆藏书，支持书名、作者或 ISBN 检索。
    参数 query 为搜索关键词。
    对于更精确地查询，支持在关键词中使用空格组合多个查询词（例如：“三体 刘慈欣”或“电路 邱”），系统会将其作为多条件综合匹配。
    遇到含有特殊符号（如“Ⅱ·”等）的书名时，请务必剔除符号将其转为空格（如将“三体Ⅱ·黑暗森林”转为“三体 黑暗森林”）后再传入。
    请注意不要分割为三部分（如“三体 Ⅱ 黑暗森林”），过多分割会导致查询结果为空。
    """

    if BOOK_DATA_SOURCE == "online":
        from app.services.catalog_service import CatalogService

        return await CatalogService.search(query)

    async with async_session() as session:
        stmt = (
            select(Book)
            .options(joinedload(Book.location))
            .where(
                or_(
                    Book.title.like(f"%{escape_like(query)}%", escape="\\"),
                    Book.author.like(f"%{escape_like(query)}%", escape="\\"),
                    Book.isbn.like(f"%{escape_like(query)}%", escape="\\"),
                )
            )
            .limit(5)
        )
        result = await session.execute(stmt)
        books = result.unique().scalars().all()
        if not books:
            return "未找到相关图书"
        lines = []
        for b in books:
            loc_str = (
                f"{b.location.floor}F-{b.location.section}-{b.location.shelf}"
                if b.location
                else "未知"
            )
            lines.append(
                f"- 《{b.title}》 作者: {b.author or '未知'} | ISBN: {b.isbn or 'N/A'} | 分类: {b.category or '未分类'} | 位置: {loc_str} | 状态: {b.status}"
            )
        return "\n".join(lines)


book_search_tool = search_books

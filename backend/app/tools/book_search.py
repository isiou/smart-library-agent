import asyncio

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import Book, Location
from app.database.sqlite import async_session

@tool
def search_books(query: str) -> str:
    """搜索图书馆藏书，支持书名、作者或ISBN检索。参数 query 是搜索关键词。"""

    async def _search():
        async with async_session() as session:
            stmt = (
                select(Book)
                .where(
                    or_(
                        Book.title.like(f"%{query}%"),
                        Book.author.like(f"%{query}%"),
                        Book.isbn.like(f"%{query}%"),
                    )
                )
                .limit(5)
            )
            result = await session.execute(stmt)
            books = result.scalars().all()
            if not books:
                return "未找到相关图书。"
            lines = []
            for b in books:
                loc_stmt = select(Location).where(Location.id == b.location_id)
                loc_result = await session.execute(loc_stmt)
                loc = loc_result.scalar_one_or_none()
                loc_str = f"{loc.floor}F-{loc.section}-{loc.shelf}" if loc else "未知"
                lines.append(
                    f"- 《{b.title}》 作者: {b.author or '未知'} | ISBN: {b.isbn or 'N/A'} | 分类: {b.category or '未分类'} | 位置: {loc_str} | 状态: {b.status}"
                )
            return "\n".join(lines)

    return asyncio.run(_search())


book_search_tool = search_books

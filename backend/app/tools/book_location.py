import asyncio

from langchain_core.tools import tool
from sqlalchemy import select

from app.database.models import Book, Location
from app.database.sqlite import async_session

@tool
def get_book_location(title: str) -> str:
    """查询图书在图书馆中的具体位置。参数 title 是书名。"""

    async def _query():
        async with async_session() as session:
            stmt = select(Book).where(Book.title.like(f"%{title}%")).limit(3)
            result = await session.execute(stmt)
            books = result.scalars().all()
            if not books:
                return f"未找到「{title}」的位置信息。"
            lines = []
            for b in books:
                loc_stmt = select(Location).where(Location.id == b.location_id)
                loc_result = await session.execute(loc_stmt)
                loc = loc_result.scalar_one_or_none()
                if loc:
                    lines.append(
                        f"《{b.title}》位于 {loc.floor}F {loc.section}区 {loc.shelf}号书架 ({loc.description or ''})"
                    )
                else:
                    lines.append(f"《{b.title}》位置信息未录入。")
            return "\n".join(lines)

    return asyncio.run(_query())


book_location_tool = get_book_location

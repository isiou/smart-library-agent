import asyncio

from langchain_core.tools import tool
from sqlalchemy import func, select

from app.database.models import Book
from app.database.sqlite import async_session

@tool
def recommend_books(preference: str = "") -> str:
    """根据偏好推荐图书。参数 preference 可以是类别（科幻、文学、历史等）或任意描述。"""

    async def _recommend():
        async with async_session() as session:
            stmt = select(Book)
            if preference:
                stmt = stmt.where(
                    Book.category.like(f"%{preference}%") | Book.description.like(f"%{preference}%")
                )
            stmt = stmt.order_by(func.random()).limit(5)
            result = await session.execute(stmt)
            books = result.scalars().all()
            if not books:
                # fallback to random popular picks
                fallback = await session.execute(select(Book).order_by(func.random()).limit(5))
                books = fallback.scalars().all()
            if not books:
                return "暂时没有图书推荐数据。"
            lines = []
            for b in books:
                lines.append(
                    f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n  {b.description or '暂无简介'}"
                )
            return "\n".join(lines)

    return asyncio.run(_recommend())


book_recommend_tool = recommend_books

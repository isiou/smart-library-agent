import asyncio

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import Regulation
from app.database.sqlite import async_session

@tool
def query_regulations(query: str) -> str:
    """搜索图书馆规章制度。参数 query 是搜索关键词。"""

    async def _search():
        async with async_session() as session:
            stmt = (
                select(Regulation)
                .where(
                    or_(
                        Regulation.title.like(f"%{query}%"),
                        Regulation.content.like(f"%{query}%"),
                    )
                )
                .limit(5)
            )
            result = await session.execute(stmt)
            regs = result.scalars().all()
            if not regs:
                return "未找到相关规章制度。"
            lines = []
            for r in regs:
                content_preview = r.content[:200] + "..." if len(r.content) > 200 else r.content
                lines.append(f"【{r.category}】{r.title}\n{content_preview}")
            return "\n\n".join(lines)

    return asyncio.run(_search())


regulation_query_tool = query_regulations

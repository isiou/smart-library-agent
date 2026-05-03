from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.config import escape_like
from app.database.models import Regulation
from app.database.sqlite import async_session

@tool
async def query_regulations(query: str) -> str:
    """搜索图书馆官方正式的规章制度、明文规定、处罚条例和正式政策。参数 query 是搜索关键词。对于非正式的常见问题或服务指南，请使用 search_knowledge_base 工具。"""

    async with async_session() as session:
        stmt = (
            select(Regulation)
            .where(
                or_(
                    Regulation.title.like(f"%{escape_like(query)}%", escape="\\"),
                    Regulation.content.like(f"%{escape_like(query)}%", escape="\\"),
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
            content_preview = (
                (r.content[:200] + "...") if (r.content and len(r.content) > 200) else (r.content or "")
            )
            lines.append(f"【{r.category}】{r.title}\n{content_preview}")
        return "\n\n".join(lines)


regulation_query_tool = query_regulations

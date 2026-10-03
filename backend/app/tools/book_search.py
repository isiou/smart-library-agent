from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import format_location, is_online_mode, like_pattern, status_label


@tool
async def search_books(query: str) -> str:
    """
    搜索图书馆藏书，支持书名、作者、ISBN 或索书号检索。
    参数 query 为搜索关键词。
    对于更精确地查询，支持在关键词中使用空格组合多个查询词（例如：“三体 刘慈欣”或“电路 邱”），系统会将其作为多条件综合匹配。
    遇到含有特殊符号（如“Ⅱ·”等）的书名时，请务必剔除符号将其转为空格（如将“三体Ⅱ·黑暗森林”转为“三体 黑暗森林”）后再传入。
    请注意不要分割为三部分（如“三体 Ⅱ 黑暗森林”），过多分割会导致查询结果为空。
    若读者给出索书号（如 I247.55/286），可直接作为 query 传入，命中精度高于书名。
    """
    if is_online_mode():
        from app.services.catalog_service import CatalogService

        return await CatalogService.search(query)

    async with async_session() as session:
        pattern = like_pattern(query)
        stmt = (
            select(Book)
            .options(joinedload(Book.location))
            .where(
                or_(
                    Book.title.like(pattern, escape="\\"),
                    Book.author.like(pattern, escape="\\"),
                    Book.isbn.like(pattern, escape="\\"),
                    # 索书号/记录号与标题同权重参与匹配：导入的 45 万条馆藏都带有
                    # call_no，读者常常直接报索书号来找书。
                    Book.call_no.like(pattern, escape="\\"),
                    Book.marc_no.like(pattern, escape="\\"),
                )
            )
            .limit(5)
        )
        result = await session.execute(stmt)
        books = result.unique().scalars().all()

    if not books:
        return "未找到相关图书"

    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} | 索书号: {b.call_no or 'N/A'} "
        f"| 分类: {b.category or '未分类'} | 位置: {format_location(b.location, b.call_no)} "
        f"| 状态: {status_label(b.status)}"
        for b in books
    )


book_search_tool = search_books

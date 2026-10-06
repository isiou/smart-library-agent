from langchain_core.tools import tool
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import format_location, is_online_mode, like_pattern, status_label


@tool
async def search_books(query: str) -> str:
    """
    用途：在图书馆馆藏中检索图书，支持书名、作者、ISBN、索书号和书目记录号。
    适用场景：用户要找书、按作者或主题查书，或提供 ISBN、索书号等标识。
    参数：query 为检索词；多个关键词用空格分隔，例如“三体 刘慈欣”。
    检索提示：索书号可直接查询；标题含特殊标点时将标点替换为空格，例如“三体Ⅱ·黑暗森林”写作“三体 黑暗森林”，不要把标点拆成额外关键词。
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

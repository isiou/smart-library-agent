from langchain_core.tools import tool
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import format_location, is_online_mode, keyword_conditions, status_label


# How many "author's other works" / "same category" suggestions to append.
_MAX_SUGGESTIONS = 3


@tool
async def get_book_detail(title: str) -> str:
    """
    用途：查询馆藏图书详情，并提供有限的同作者或同类馆藏线索。
    适用场景：用户追问某本书的简介、作者、出版社、馆藏信息或相似读物。
    参数：title 为图书名称，支持模糊匹配；本地馆藏模式下多个关键词用空格分隔并按 AND 匹配。
    检索提示：标题含特殊标点时用空格替代，例如“三体Ⅱ·黑暗森林”写作“三体 黑暗森林”；避免把标点单独拆成关键词。
    """
    if is_online_mode():
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_detail(title)

    conditions = keyword_conditions((Book.title,), title)
    if not conditions:
        return "请提供书名"

    async with async_session() as session:
        stmt = select(Book).options(joinedload(Book.location)).where(*conditions).limit(1)
        result = await session.execute(stmt)
        book = result.unique().scalars().first()
        if not book:
            return f"未找到《{title}》的详细信息"

        parts: list[str] = [
            f"《{book.title}》\n"
            f"  作者: {book.author or '未知'} | 出版社: {book.publisher or '未知'}\n"
            f"  索书号: {book.call_no or 'N/A'} | 分类: {book.category or '未分类'}\n"
            f"  位置: {format_location(book.location, book.call_no)} | 状态: {status_label(book.status)}\n"
            f"  简介: {book.description or '暂无简介'}"
        ]

        # Author's other works
        if book.author:
            others = (
                await session.execute(
                    select(Book.title)
                    .where(Book.author == book.author, Book.id != book.id)
                    .limit(_MAX_SUGGESTIONS)
                )
            ).all()
            if others:
                parts.append("\n该作者的其他馆藏: " + ", ".join(f"《{b.title}》" for b in others))

        # Same-category suggestions
        if book.category:
            same_category = (
                await session.execute(
                    select(Book.title, Book.author, Book.status)
                    .where(Book.category == book.category, Book.id != book.id)
                    .order_by(func.random())
                    .limit(_MAX_SUGGESTIONS)
                )
            ).all()
            if same_category:
                lines = [f"\n同类图书推荐 ({book.category}):"]
                lines.extend(
                    f"  - 《{cb.title}》 作者: {cb.author or '未知'} [{status_label(cb.status)}]"
                    for cb in same_category
                )
                parts.append("\n".join(lines))

    return "\n".join(parts)


book_detail_tool = get_book_detail

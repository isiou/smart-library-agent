from langchain_core.tools import tool
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.common import format_location, is_online_mode, like_pattern, status_label


# How many "author's other works" / "same category" suggestions to append.
_MAX_SUGGESTIONS = 3


@tool
async def get_book_detail(title: str) -> str:
    """
    获取指定图书的详细信息，包括书名、作者等信息。
    当用户想要了解某本书的具体详情，或对推荐结果中的某本书表示兴趣，亦或是询问“这本书怎么样”、“还有类似的书吗”时使用。
    参数 title 为图书名称，支持模糊查询。
    重要指令：遇到书名含有特殊标点时如《三体Ⅱ·黑暗森林》时，为了提高命中率请剔除特殊标点转为空格再查询，如传入“三体 黑暗森林”。
    如果在尝试后仍未找到相关图书，请不要再尝试过度分割书名（如“三体 Ⅱ 黑暗森林”），过多分割会导致查询结果为空。
    """
    if is_online_mode():
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_detail(title)

    async with async_session() as session:
        stmt = (
            select(Book)
            .options(joinedload(Book.location))
            .where(Book.title.like(like_pattern(title), escape="\\"))
            .limit(1)
        )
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

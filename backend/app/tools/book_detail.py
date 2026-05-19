from langchain_core.tools import tool
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.config import BOOK_DATA_SOURCE, escape_like
from app.database.models import Book
from app.database.session import async_session


@tool
async def get_book_detail(title: str) -> str:
    """
    获取指定图书的详细信息，包括书名、作者等信息。
    当用户想要了解某本书的具体详情，或对推荐结果中的某本书表示兴趣，亦或是询问“这本书怎么样”、“还有类似的书吗”时使用。
    参数 title 为图书名称，支持模糊查询。
    重要指令：遇到书名含有特殊标点时如《三体Ⅱ·黑暗森林》时，为了提高命中率请剔除特殊标点转为空格再查询，如传入“三体 黑暗森林”。
    如果在尝试后仍未找到相关图书，请不要再尝试过度分割书名（如“三体 Ⅱ 黑暗森林”），过多分割会导致查询结果为空。
    """

    if BOOK_DATA_SOURCE == "online":
        from app.services.catalog_service import CatalogService

        return await CatalogService.get_detail(title)

    async with async_session() as session:
        # 1. Find the book (exact or close match)
        stmt = (
            select(Book)
            .options(joinedload(Book.location))
            .where(Book.title.like(f"%{escape_like(title)}%", escape="\\"))
            .limit(1)
        )
        result = await session.execute(stmt)
        book = result.unique().scalars().first()
        if not book:
            return f"未找到《{title}》的详细信息"

        parts: list[str] = []

        # Full book info
        loc_str = (
            f"{book.location.floor}F {book.location.section}区 {book.location.shelf}号书架"
            if book.location
            else "未录入"
        )
        status_label = {
            "available": "可借",
            "borrowed": "已借出",
            "reserved": "已预约",
        }.get(book.status, book.status)
        parts.append(
            f"《{book.title}》\n"
            f"  作者: {book.author or '未知'} | 出版社: {book.publisher or '未知'}\n"
            f"  ISBN: {book.isbn or 'N/A'} | 分类: {book.category or '未分类'}\n"
            f"  位置: {loc_str} | 状态: {status_label}\n"
            f"  简介: {book.description or '暂无简介'}"
        )

        # 2. Author's other books
        if book.author:
            other_author = await session.execute(
                select(Book.title, Book.category)
                .where(Book.author == book.author, Book.id != book.id)
                .limit(3)
            )
            author_books = other_author.all()
            if author_books:
                books_str = ", ".join(f"《{b.title}》" for b in author_books)
                parts.append(f"\n该作者的其他馆藏: {books_str}")

        # 3. Same category books
        if book.category:
            cat_books_result = await session.execute(
                select(Book.title, Book.author, Book.status)
                .where(Book.category == book.category, Book.id != book.id)
                .order_by(func.random())
                .limit(3)
            )
            cat_books = cat_books_result.all()
            if cat_books:
                lines = [f"\n同类图书推荐 ({book.category}):"]
                for cb in cat_books:
                    s = {
                        "available": "可借",
                        "borrowed": "已借出",
                        "reserved": "已预约",
                    }.get(cb.status, cb.status)
                    lines.append(
                        f"  - 《{cb.title}》 作者: {cb.author or '未知'} [{s}]"
                    )
                parts.append("\n".join(lines))

        return "\n".join(parts)


book_detail_tool = get_book_detail

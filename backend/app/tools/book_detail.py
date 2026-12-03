"""图书详情工具"""

from langchain_core.tools import tool
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.tools.arguments import clean_text, tool_guard
from app.tools.common import (
    format_location,
    identifier_conditions,
    is_online_mode,
    keyword_conditions,
    status_label,
)


# 附带推荐线索的条数
_MAX_SUGGESTIONS = 3


def _format_local_detail(book: Book) -> str:
    """将本地馆藏详情格式化为展示文本"""
    parts: list[str] = [
        f"《{book.title}》\n"
        f"  作者: {book.author or '未知'} | 出版社: {book.publisher or '未知'}\n"
        f"  ISBN: {book.isbn or 'N/A'} | 索书号: {book.call_no or 'N/A'} "
        f"| 分类: {book.category or '未分类'}\n"
        f"  位置: {format_location(book.location, book.call_no)} | 状态: {status_label(book.status)}\n"
        f"  简介: {book.description or '暂无简介'}"
    ]
    if book.marc_no:
        parts.append(f"  书目记录号: {book.marc_no}")
    return "\n".join(parts)


def _format_online_holdings(book) -> list[str]:
    """将在线馆藏复本格式化为展示行"""
    if not book.holdings:
        return ["  馆藏: 在线目录暂未返回复本记录"]
    lines = [f"  馆藏: 共 {book.total_holdings} 本，可借 {book.available_holdings} 本"]
    for index, holding in enumerate(book.holdings[:5], 1):
        place = holding.location or "馆藏地未知"
        if holding.shelf:
            place = f"{place} {holding.shelf}"
        line = f"  {index}. {place} | 状态: {holding.status or '未知'}"
        if holding.call_no:
            line += f" | 索书号: {holding.call_no}"
        if holding.barcode:
            line += f" | 条码号: {holding.barcode}"
        lines.append(line)
    if book.total_holdings > 5:
        lines.append(f"  其余 {book.total_holdings - 5} 条复本可在馆藏详情中查看")
    return lines


def _format_online_detail(book) -> str:
    """将在线书目详情格式化为展示文本"""
    parts = [
        f"《{book.title}》\n"
        f"  作者: {book.author or '未知'} | 出版社: {book.publisher or '未知'} "
        f"| 出版年: {book.pub_year or '未知'}\n"
        f"  ISBN: {book.isbn or 'N/A'} | 索书号: {book.call_no or 'N/A'} "
        f"| 分类: {book.category or '未分类'}\n"
        f"  文献类型: {book.doc_type or '未知'} | 书目记录号: {book.marc_no}"
    ]
    if book.series:
        parts.append(f"  丛编: {book.series}")
    if book.physical:
        parts.append(f"  载体形态: {book.physical}")
    if book.subjects:
        parts.append(f"  主题: {book.subjects}")
    parts.extend(_format_online_holdings(book))
    if book.description:
        parts.append(f"  简介: {book.description}")
    else:
        parts.append("  简介: 在线目录未提供简介")
    return "\n".join(parts)


async def _online_suggestions(book) -> list[str]:
    """查询同作者与同类书目线索"""
    from app.services.catalog_service import CatalogError, CatalogService

    suggestions: list[str] = []
    if book.author:
        try:
            result = await CatalogService.search_books(
                book.author,
                field="author",
                page_size=_MAX_SUGGESTIONS + 2,
            )
            others = [item for item in result.items if item.marc_no != book.marc_no][
                :_MAX_SUGGESTIONS
            ]
            if others:
                suggestions.append(
                    "该作者的其他在线馆藏: "
                    + ", ".join(f"《{item.title}》" for item in others)
                )
        except CatalogError:
            pass

    if book.category:
        try:
            result = await CatalogService.search_books(
                book.category,
                field="classification",
                page_size=_MAX_SUGGESTIONS + 2,
            )
            others = [item for item in result.items if item.marc_no != book.marc_no][
                :_MAX_SUGGESTIONS
            ]
            if others:
                suggestions.append(
                    f"同类图书推荐 ({book.category}): "
                    + ", ".join(f"《{item.title}》" for item in others)
                )
        except CatalogError:
            pass
    return suggestions


@tool
@tool_guard("图书详情查询暂时不可用，请稍后重试。")
async def get_book_detail(marc_no: str = "", title: str = "") -> str:
    """
    工具作用：查询单本图书的详情，并给出至多 3 条同作者或同类馆藏线索。
    使用条件：读者追问某本书的简介、作者、出版社、馆藏信息或相似读物时调用。只问位置或借阅状态时改用 `get_book_location`；按主题找书时改用 `search_books` 或 `recommend_books`。
    参数与可选：`marc_no` 为书目记录号，优先使用；`title` 为书名，支持模糊匹配。两者至少提供一项。
    返回值：返回书目详情与馆藏复本；本地模式另附至多 3 条同作者馆藏与 3 条同类图书，在线模式另附至多 3 条同作者与 3 条同类线索。
    失败与边界：在线模式实时查询 OPAC，简介缺失时如实说明，不补充外部资料；不执行预约、委托或借阅操作。
    """
    title = clean_text(title)
    marc_no = clean_text(marc_no)
    if not title and not marc_no:
        return "参数错误：请提供书名或书目记录号。"

    if is_online_mode():
        from app.services.catalog_service import CatalogError, CatalogService

        try:
            book = None
            if marc_no:
                book = await CatalogService.get_detail(marc_no)
            if book is None and title:
                book = await CatalogService.find_detail(title)
        except CatalogError as exc:
            return str(exc)

        if book is None:
            asked = marc_no or title
            return f"未找到“{asked}”的在线书目详情。请核对书名或书目记录号。"

        parts = [_format_online_detail(book)]
        parts.extend(await _online_suggestions(book))
        return "\n".join(parts)

    async with async_session() as session:
        book = None
        if marc_no:
            result = await session.execute(
                select(Book)
                .options(joinedload(Book.location))
                .where(*identifier_conditions(marc_no=marc_no))
            )
            book = result.unique().scalars().first()
        if book is None and title:
            conditions = keyword_conditions((Book.title,), title)
            if not conditions:
                return "参数错误：请提供书名或书目记录号。"
            result = await session.execute(
                select(Book)
                .options(joinedload(Book.location))
                .where(*conditions)
                .limit(1)
            )
            book = result.unique().scalars().first()
        if not book:
            asked = marc_no or title
            return f"未找到《{asked}》的详细信息。请核对书名或书目记录号。"

        parts = [_format_local_detail(book)]

        # 同作者的其他馆藏
        if book.author:
            others = (
                await session.execute(
                    select(Book.title)
                    .where(Book.author == book.author, Book.id != book.id)
                    .limit(_MAX_SUGGESTIONS)
                )
            ).all()
            if others:
                parts.append(
                    "\n该作者的其他馆藏: " + ", ".join(f"《{b.title}》" for b in others)
                )

        # 同类图书建议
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

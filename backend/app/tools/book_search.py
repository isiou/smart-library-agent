"""馆藏检索工具：本地 SQLite 与在线 OPAC 共用同一个工具入口。"""

from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.services.catalog_fields import normalize_search_field
from app.tools.common import (
    format_location,
    is_online_mode,
    keyword_conditions,
    status_label,
)


_MAX_RESULTS = 5

# 本地库支持的字段。OPAC 的 subject / publisher / series 由在线服务内部使用，
# 不在对话工具的参数里暴露，避免模型把只在一边存在的字段当成通用能力。
_LOCAL_FIELD_COLUMNS = {
    "any": (Book.title, Book.author, Book.isbn, Book.call_no, Book.marc_no),
    "title": (Book.title,),
    "author": (Book.author,),
    "isbn": (Book.isbn,),
    "call_no": (Book.call_no,),
}


def _format_local_books(books: list[Book]) -> str:
    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} "
        f"| ISBN: {b.isbn or 'N/A'} "
        f"| 索书号: {b.call_no or '未知'} "
        f"| 位置: {format_location(b.location, b.call_no)} "
        f"| 状态: {status_label(b.status)}"
        for b in books
    )


def _format_online_books(result) -> str:
    if not result.items:
        return "未在在线目录中找到相关图书"
    lines = [f"在线目录命中 {result.total} 条，显示前 {len(result.items)} 条："]
    for item in result.items:
        lines.append(
            f"- 《{item.title}》 作者: {item.author or '未知'} "
            f"| 出版社: {item.publisher or '未知'} "
            f"| 出版年: {item.pub_year or '未知'} "
            f"| ISBN: {item.isbn or 'N/A'} "
            f"| 索书号: {item.call_no or '未知'} "
            f"| marc_no: {item.marc_no}"
        )
    if result.total > len(result.items):
        lines.append("如需更多结果，请缩小关键词或改用题名/作者检索。")
    return "\n".join(lines)


@tool
async def search_books(query: str, field: str = "any") -> str:
    """用途：检索图书馆书目，支持书名、作者、ISBN、索书号与书目记录号。
    适用：用户要找书、按作者或关键词查书，或提供 ISBN / 索书号 / 记录号。
    不适用：已知具体书名要查详情用 get_book_detail；查架位用 get_book_location；馆外新书用 search_books_online。
    参数：query 为检索词；field 可选 any / title / author / isbn / call_no / marc_no，默认 any，多个关键词用空格分隔。
    返回：最多 5 条匹配书目，含标题、作者、ISBN、索书号、架位与状态；在线模式含 marc_no。
    边界：在线模式实时查询 OPAC，不含本地借阅状态；标题含特殊标点时用空格替代。
    """
    query = (query or "").strip()
    if not query:
        return "请提供检索词"

    normalized_field = normalize_search_field(field)

    if is_online_mode():
        from app.services.catalog_service import CatalogError, CatalogService

        try:
            result = await CatalogService.search_books(
                query,
                field=normalized_field,
                page_size=_MAX_RESULTS,
            )
        except CatalogError as exc:
            return str(exc)
        return _format_online_books(result)

    if normalized_field == "marc_no":
        conditions = [Book.marc_no == query]
    else:
        columns = _LOCAL_FIELD_COLUMNS.get(normalized_field, _LOCAL_FIELD_COLUMNS["any"])
        conditions = keyword_conditions(columns, query)
    if not conditions:
        return "请提供检索词"

    async with async_session() as session:
        stmt = select(Book).options(joinedload(Book.location)).where(*conditions).limit(_MAX_RESULTS)
        books = list((await session.execute(stmt)).unique().scalars().all())

    if not books:
        return "未找到相关图书"
    return _format_local_books(books)


book_search_tool = search_books

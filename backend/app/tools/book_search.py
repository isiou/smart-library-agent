"""馆藏检索工具"""

import asyncio
import logging

from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import async_session
from app.services.catalog_fields import normalize_search_field
from app.tools.arguments import clamp_int, clean_text
from app.tools.common import (
    format_location,
    identifier_conditions,
    is_online_mode,
    keyword_conditions,
    local_card_items,
    online_card_items,
    publish_books_card,
    status_label,
)


_MAX_RESULTS = 10
_ONLINE_RETRY_DELAY_SECONDS = 0.2

logger = logging.getLogger(__name__)

_SEARCH_CARD_NOTE = (
    "\n\n（以上检索结果已由界面以卡片呈现，回答中概括结论即可，不要逐条复述书目字段。）"
)

# 工具参数仅暴露本地库支持的检索字段
_LOCAL_FIELD_COLUMNS = {
    "any": (Book.title, Book.author, Book.isbn, Book.call_no, Book.marc_no),
    "title": (Book.title,),
    "author": (Book.author,),
    "isbn": (Book.isbn,),
    "call_no": (Book.call_no,),
}


def _format_local_books(books: list[Book]) -> str:
    """将本地检索结果格式化为行列表"""
    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} "
        f"| ISBN: {b.isbn or 'N/A'} "
        f"| 索书号: {b.call_no or '未知'} "
        f"| 位置: {format_location(b.location, b.call_no)} "
        f"| 状态: {status_label(b.status)}"
        for b in books
    )


def _format_online_books_for_search(result) -> str:
    """将在线检索结果格式化为行列表"""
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
        lines.append(
            "当前只展示候选页，不代表全部馆藏；如需更多结果，请缩小关键词或改用其它书目工具。"
        )
    return "\n".join(lines)


@tool
async def search_books(query: str, field: str = "any", limit: int = 10) -> str:
    """
    工具作用：检索馆藏书目，支持按书名、作者、ISBN、索书号与书目记录号查找图书。
    使用条件：读者要找书、按作者或关键词查书，或提供 ISBN、索书号、书目记录号时调用。已知具体书名要查详情时改用 `get_book_detail`；查架位或借阅状态时改用 `get_book_location`；查馆藏之外的公开网络信息时改用 `search_web`（需联网）。
    参数与可选：`query` 为必填检索词，多个关键词用空格分隔；`field` 为可选字段，取 `any`、`title`、`author`、`isbn`、`call_no` 或 `marc_no`，默认 `any`。按主题、年份或方向找书时使用 `any`，只有已确认完整书名时才使用 `title`；`limit` 为返回条数，范围 1–20，默认 10。
    返回值：返回不超过 `limit` 条匹配书目。本地模式含题名、作者、ISBN、索书号、架位与借阅状态；在线模式含题名、责任者、出版社、出版年、ISBN、索书号与书目记录号。单次结果只是候选页，不代表全部馆藏。
    失败与边界：在线模式实时查询 OPAC，不含本地借阅状态与馆藏位置；检索失败或超时时如实说明，不编造书目。书名含特殊标点时，转成空格分隔的纯文字再检索。
    Args:
        query: 检索词
        field: 检索字段
        limit: 返回条数上限
    """
    query = clean_text(query)
    if not query:
        return "参数错误：请提供检索词。"

    limit = clamp_int(limit, default=_MAX_RESULTS, minimum=1, maximum=20)
    normalized_field = normalize_search_field(field)

    if is_online_mode():
        from app.services.catalog_service import (
            CatalogError,
            CatalogInputError,
            CatalogService,
        )

        async def online_search():
            try:
                return await CatalogService.search_books(
                    query,
                    field=normalized_field,
                    page_size=limit,
                )
            except CatalogInputError:
                raise
            except CatalogError as exc:
                # 瞬时错误短延迟重试一次
                logger.warning(
                    "目录错误后重试图书检索，查询长度 %d，字段 %s，错误 %s",
                    len(query or ""),
                    normalized_field,
                    exc,
                )
                await asyncio.sleep(_ONLINE_RETRY_DELAY_SECONDS)
                return await CatalogService.search_books(
                    query,
                    field=normalized_field,
                    page_size=limit,
                )

        try:
            result = await online_search()
        except CatalogError as exc:
            logger.warning(
                "图书检索失败，查询长度 %d，字段 %s，错误 %s",
                len(query or ""),
                normalized_field,
                exc,
            )
            return str(exc)
        text = _format_online_books_for_search(result)
        if result.items and publish_books_card(
            "search", online_card_items(result.items)
        ):
            text += _SEARCH_CARD_NOTE
        return text

    if normalized_field == "marc_no":
        conditions = identifier_conditions(marc_no=query)
    else:
        columns = _LOCAL_FIELD_COLUMNS.get(
            normalized_field, _LOCAL_FIELD_COLUMNS["any"]
        )
        conditions = keyword_conditions(columns, query)
    if not conditions:
        return "参数错误：请提供检索词。"

    try:
        async with async_session() as session:
            stmt = (
                select(Book)
                .options(joinedload(Book.location))
                .where(*conditions)
                .limit(limit)
            )
            books = list((await session.execute(stmt)).unique().scalars().all())
    except Exception:
        logger.exception(
            "search_books local lookup failed: query_len=%d", len(query or "")
        )
        return "馆藏检索暂时不可用，请稍后重试。"

    if not books:
        return "未找到相关图书。可以更换关键词，或改用作者、ISBN、索书号检索。"
    text = _format_local_books(books)
    if publish_books_card("search", local_card_items(books)):
        text += _SEARCH_CARD_NOTE
    return text

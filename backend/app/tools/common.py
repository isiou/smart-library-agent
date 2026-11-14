"""图书工具的共享辅助函数：数据源分发、借阅状态标签、架位格式化与书目卡片条目。"""

from __future__ import annotations

from sqlalchemy import or_

from app.config import BOOK_DATA_SOURCE
from app.utils.context import get_cards_collector
from app.utils.sql import like_pattern


# 借阅状态 -> 中文标签，与 models.Book 的 CheckConstraint 取值一致。
STATUS_LABELS: dict[str, str] = {
    "available": "可借",
    "borrowed": "已借出",
    "reserved": "已预约",
}


def status_label(status: str | None) -> str:
    """把借阅状态转成中文标签，未知取值原样返回。

    Args:
        status: 借阅状态取值。
    """
    if not status:
        return "未知"
    return STATUS_LABELS.get(status, status)


def is_online_mode() -> bool:
    """图书数据是否取自 OPAC 书目端点。"""
    return BOOK_DATA_SOURCE == "online"


def publish_books_card(mode: str, items: list[dict]) -> bool:
    """把结构化书目交给本轮对话的卡片收集器。

    Args:
        mode: 卡片模式，取 `recommend`、`search` 或 `location`。
        items: 书目卡片条目列表。

    Returns:
        是否真的发布；不在对话请求内或条目为空时为 False。
    """
    collector = get_cards_collector()
    if collector is None or not items:
        return False
    collector.add("books", mode, items)
    return True


def format_location(location, call_no: str | None = None) -> str:
    """渲染一本书的架位，没有架位行时按索书号排架兜底。

    Args:
        location: 架位行，可为 None。
        call_no: 索书号，无架位时用作兜底。
    """
    if location is None:
        if call_no:
            return f"按索书号 {call_no} 排架"
        return "未知"
    parts = []
    if location.floor is not None:
        parts.append(f"{location.floor}F")
    if location.section:
        parts.append(f"{location.section}区")
    if location.shelf:
        parts.append(f"{location.shelf}号书架")
    if not parts:
        return f"按索书号 {call_no} 排架" if call_no else "未知"
    return " ".join(parts)


def keyword_conditions(columns, query: str) -> list:
    """把空格分隔的关键词转成 AND 条件，每个词可在任一给定列命中。

    Args:
        columns: 候选检索列。
        query: 空格分隔的关键词。
    """
    terms = [term for term in (query or "").split() if term]
    return [or_(*(column.like(like_pattern(term), escape="\\") for column in columns)) for term in terms]


def identifier_conditions(marc_no: str = "", call_no: str = "") -> list:
    """馆藏自有编号（书目记录号与索书号）的精确匹配条件，两个都没给时返回空列表。

    Args:
        marc_no: 书目记录号。
        call_no: 索书号。
    """
    from app.database.models import Book

    conditions = []
    if (marc_no or "").strip():
        conditions.append(Book.marc_no == marc_no.strip())
    if (call_no or "").strip():
        conditions.append(Book.call_no == call_no.strip())
    return conditions


def local_card_items(books: list) -> list[dict]:
    """本地馆藏的书目卡片条目，检索与架位工具共用。

    Args:
        books: 本地 Book 行列表。
    """
    return [
        {
            "book_id": b.id,
            "marc_no": b.marc_no or None,
            "title": b.title,
            "author": b.author or None,
            "category": b.category or None,
            "call_no": b.call_no or None,
            "year": None,
            "publisher": b.publisher or None,
            "status": status_label(b.status),
            "location": format_location(b.location, b.call_no),
            "source": "db",
            "holdings": [],
            "holdings_total": 0,
        }
        for b in books
    ]


def online_card_items(books: list) -> list[dict]:
    """在线 OPAC 的书目卡片条目，字段与本地卡片对齐。

    Args:
        books: 在线书目结果列表。
    """
    return [
        {
            "book_id": None,
            "marc_no": item.marc_no or None,
            "title": item.title,
            "author": item.author or None,
            "category": item.category or None,
            "call_no": item.call_no or None,
            "year": item.pub_year or None,
            "publisher": item.publisher or None,
            "status": item.status or None,
            "location": None,
            "source": "opac",
            "holdings": [],
            "holdings_total": item.total_holdings or 0,
        }
        for item in books
    ]

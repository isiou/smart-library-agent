"""图书工具共享辅助函数"""

from __future__ import annotations

from sqlalchemy import or_

from app.config import BOOK_DATA_SOURCE
from app.utils.context import get_cards_collector
from app.utils.sql import like_pattern


# 借阅状态中文标签表
STATUS_LABELS: dict[str, str] = {
    "available": "可借",
    "borrowed": "已借出",
    "reserved": "已预约",
}


def status_label(status: str | None) -> str:
    """将借阅状态转为中文标签

    Args:
        status: 借阅状态取值

    Returns:
        文本结果
    """
    if not status:
        return "未知"
    return STATUS_LABELS.get(status, status)


def is_online_mode() -> bool:
    """判断书目数据是否来自在线目录

    Returns:
        布尔结果
    """
    return BOOK_DATA_SOURCE == "online"


def publish_books_card(mode: str, items: list[dict]) -> bool:
    """发布书目卡片到本轮对话

    Args:
        mode: 卡片模式
        items: 卡片条目列表

    Returns:
        是否成功发布
    """
    collector = get_cards_collector()
    if collector is None or not items:
        return False
    collector.add("books", mode, items)
    return True


def format_location(location, call_no: str | None = None) -> str:
    """渲染图书架位

    Args:
        location: 架位行
        call_no: 索书号

    Returns:
        文本结果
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
    """构造关键词跨列 AND 条件

    Args:
        columns: 检索列
        query: 关键词串

    Returns:
        列表结果
    """
    terms = [term for term in (query or "").split() if term]
    return [or_(*(column.like(like_pattern(term), escape="\\") for column in columns)) for term in terms]


def identifier_conditions(marc_no: str = "", call_no: str = "") -> list:
    """构造馆藏编号精确匹配条件

    Args:
        marc_no: 书目记录号
        call_no: 索书号

    Returns:
        列表结果
    """
    from app.database.models import Book

    conditions = []
    if (marc_no or "").strip():
        conditions.append(Book.marc_no == marc_no.strip())
    if (call_no or "").strip():
        conditions.append(Book.call_no == call_no.strip())
    return conditions


def local_card_items(books: list) -> list[dict]:
    """构造本地书目卡片条目

    Args:
        books: 本地书目行列表

    Returns:
        处理结果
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
    """构造在线书目卡片条目

    Args:
        books: 在线书目结果列表

    Returns:
        处理结果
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

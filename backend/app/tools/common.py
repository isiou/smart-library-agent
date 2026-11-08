"""图书工具的共享辅助函数。

`BOOK_DATA_SOURCE` 分发、借阅状态中文标签与架位格式化统一收在这里，四个图书工具
因此共享同一套说法，而不是各写一份。
"""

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
    """把借阅状态转成中文标签，未知取值原样返回。"""
    if not status:
        return "未知"
    return STATUS_LABELS.get(status, status)


def is_online_mode() -> bool:
    """图书数据是否取自 OPAC 书目接口。"""
    return BOOK_DATA_SOURCE == "online"


def publish_books_card(mode: str, items: list[dict]) -> bool:
    """把结构化书目交给本轮对话的卡片收集器，返回是否真的发布。

    `mode` 取 `recommend`、`search` 或 `location`；不在对话请求里（脚本或测试直接调用工具）
    时没有收集器，工具照常只返回文本。
    """
    collector = get_cards_collector()
    if collector is None or not items:
        return False
    collector.add("books", mode, items)
    return True


def format_location(location, call_no: str | None = None) -> str:
    """渲染一本书的架位。

    库里有两个形态的图书，因此有两种结果：

    - 有 `Location` 行（播种的 22 本演示图书）-> `3F B区 B-12号书架`。
    - 没有 `Location` 但有索书号 —— 导入的整批馆藏（45.3 万条）都是这样。中文
      图书馆按索书号排架，所以索书号本身就是架位；对它返回「位置未录入」会让
      `get_book_location` 对每一本真实馆藏都失效。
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
    """把空格分隔的关键词转成 AND 条件；每个词可在任一给定列命中。

    提示词要求模型把书名标点替换为空格（如「三体 黑暗森林」）。如果整串只做一个
    `LIKE '%三体 黑暗森林%'`，它不会命中《三体Ⅱ·黑暗森林》—— 口头约定与实现就
    不一致。拆词后按 AND 组合，既能跨「书名/作者」字段匹配，也保留了每个词必须
    出现的约束。
    """
    terms = [term for term in (query or "").split() if term]
    return [or_(*(column.like(like_pattern(term), escape="\\") for column in columns)) for term in terms]


def identifier_conditions(marc_no: str = "", call_no: str = "") -> list:
    """馆藏自有编号（书目记录号与索书号）的精确匹配条件。

    这两列都由开放数据导入在本机填充（45.3 万条记录带 `marc_no` 与 `call_no`），
    所以它们是最精确的检索入口，远好于按书名模糊匹配 —— 图书工具只按书名匹配时
    等于否认了这两个编号在本地可用。

    两个编号都没给时返回空列表。
    """
    from app.database.models import Book

    conditions = []
    if (marc_no or "").strip():
        conditions.append(Book.marc_no == marc_no.strip())
    if (call_no or "").strip():
        conditions.append(Book.call_no == call_no.strip())
    return conditions


def local_card_items(books: list) -> list[dict]:
    """本地馆藏的书目卡片条目；检索与架位工具共用，避免字段漂移。"""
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
    """在线 OPAC 的书目卡片条目；检索与推荐工具共用，字段与本地卡片对齐。"""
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

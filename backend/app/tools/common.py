"""Shared helpers for the book tools.

Before this module existed, each of the four book tools carried its own copy of
the ``BOOK_DATA_SOURCE`` dispatch, its own status-label mapping and its own way of
formatting a shelf address (``1F-A-A-01`` vs ``1F A区 A-01号书架``). Consolidated
here so the agent sees one consistent vocabulary.
"""

from __future__ import annotations

from sqlalchemy import or_

from app.config import BOOK_DATA_SOURCE


# Shelf status -> Chinese label. Previously duplicated in book_detail.py (twice)
# and re-validated in app/schemas/admin.py.
STATUS_LABELS: dict[str, str] = {
    "available": "可借",
    "borrowed": "已借出",
    "reserved": "已预约",
}

# Book.status values allowed by the DB CheckConstraint (see models.Book).
BOOK_STATUSES = tuple(STATUS_LABELS)


def status_label(status: str | None) -> str:
    """Chinese label for a book status, falling back to the raw value."""
    if not status:
        return "未知"
    return STATUS_LABELS.get(status, status)


def is_online_mode() -> bool:
    """True when book data should come from the OPAC catalogue API."""
    return BOOK_DATA_SOURCE == "online"


def format_location(location, call_no: str | None = None) -> str:
    """Render a book's shelf address.

    Two cases, because the database holds two kinds of book:

    * A ``Location`` row (the 22 seeded demo books) -> ``3F B区 B-12号书架``.
    * No ``Location`` but a call number — which is the case for essentially the whole
      imported catalog (453k records). Chinese libraries shelve *by call number*, so
      the call number **is** the shelf address; returning "位置未录入" for it would
      make ``get_book_location`` useless for every real holding.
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


def like_pattern(value: str) -> str:
    """Build a ``%value%`` LIKE pattern with escapes applied."""
    from app.utils.sql import escape_like

    return f"%{escape_like(value)}%"


def keyword_conditions(columns, query: str) -> list:
    """把空格分隔的关键词转成 AND 条件；每个词可在任一给定列命中。

    提示词要求模型把书名标点替换为空格（如「三体 黑暗森林」）。如果整串只做一个
    ``LIKE '%三体 黑暗森林%'``，它不会命中《三体Ⅱ·黑暗森林》—— 这正是口头约定与
    实现不一致的地方。拆词后按 AND 组合，既能跨「书名/作者」字段匹配，也保留了
    每个词必须出现的约束。
    """
    terms = [term for term in (query or "").split() if term]
    return [or_(*(column.like(like_pattern(term), escape="\\") for column in columns)) for term in terms]


def identifier_conditions(marc_no: str = "", call_no: str = "") -> list:
    """Exact-match conditions for the library's own book identifiers.

    Both columns are populated locally by the open-data import (453k records carry a
    ``marc_no`` and a ``call_no``), so they are the *most precise* lookup available —
    far better than a fuzzy title match, which is what the book tools used to fall
    back to while claiming these identifiers did not exist locally.

    Returns an empty list when neither identifier is supplied.
    """
    from app.database.models import Book

    conditions = []
    if (marc_no or "").strip():
        conditions.append(Book.marc_no == marc_no.strip())
    if (call_no or "").strip():
        conditions.append(Book.call_no == call_no.strip())
    return conditions

"""把用户的图书反馈匹配到最近的 RecommendationRecord 行。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import RecommendationRecord


logger = logging.getLogger(__name__)

RECENT_RECORDS_LIMIT = 20


# 短于两字的书名不足以指认一本书，避免单字反馈命中不相干的长题名。
_MIN_TITLE_LEN = 2

# 不携带身份信息的装饰：书名号与分隔符。
_TITLE_DECORATION = str.maketrans("", "", "《》〈〉「」『』()（）[]【】 \t\u3000")


def _normalize_title(title: str) -> str:
    return (title or "").strip().translate(_TITLE_DECORATION).strip()


def title_matches_feedback(book_title: str, stored_title: str) -> bool:
    """判断反馈书名是否命中推荐题名：剥装饰后按前缀匹配，较短一侧至少两字。

    Args:
        book_title: 用户反馈的书名。
        stored_title: 推荐记录里存储的题名。
    """
    bt = _normalize_title(book_title)
    st = _normalize_title(stored_title)
    if not bt or not st:
        return False
    if bt == st:
        return True
    shorter, longer = (bt, st) if len(bt) <= len(st) else (st, bt)
    if len(shorter) < _MIN_TITLE_LEN:
        return False
    return longer.startswith(shorter)


def _normalize_recommended_books(rec_books: Any) -> list[dict[str, Any]]:
    """返回可直接赋给 JSON 列的字典副本列表。"""
    if not isinstance(rec_books, list):
        return []
    out: list[dict[str, Any]] = []
    for b in rec_books:
        if isinstance(b, dict):
            out.append(dict(b))
        else:
            out.append({"title": str(b)})
    return out


async def apply_recommendation_feedback(
    session: AsyncSession,
    user_id: int,
    book_title: str,
    interested: bool,
) -> bool:
    """在最近 N 条推荐记录里给命中且最新的一条置上 accepted，更新到行时返回 True。

    Args:
        user_id: 用户 ID
        book_title: 书名
        interested: 读者是否感兴趣
    """
    bt = (book_title or "").strip()
    if not bt:
        logger.warning("apply_recommendation_feedback: empty book_title, skipping")
        return False

    result = await session.execute(
        select(RecommendationRecord)
        .where(RecommendationRecord.user_id == user_id)
        .order_by(RecommendationRecord.created_at.desc())
        .limit(RECENT_RECORDS_LIMIT)
    )
    for rec in result.scalars().all():
        books = _normalize_recommended_books(rec.recommended_books)
        matched = False
        for nb in books:
            t = (nb.get("title") or "").strip()
            if title_matches_feedback(bt, t):
                nb["accepted"] = interested
                matched = True
        if matched:
            rec.recommended_books = books
            rec.accepted = interested
            await session.commit()
            return True

    return False


async def record_recommendation_feedback(
    session: AsyncSession,
    user_id: int,
    book_title: str,
    interested: bool,
) -> bool:
    """记录反馈并返回是否命中已有推荐，未命中时落一条轻量兜底记录。

    Args:
        user_id: 用户 ID
        book_title: 书名
        interested: 读者是否感兴趣
    """
    matched = await apply_recommendation_feedback(
        session,
        user_id,
        book_title,
        interested,
    )
    if matched:
        return True

    title = (book_title or "").strip()
    if not title:
        return False

    session.add(
        RecommendationRecord(
            user_id=user_id,
            query_context="frontend_feedback",
            keywords_used=[title],
            recommended_books=[
                {
                    "title": title,
                    "accepted": interested,
                    "source": "feedback",
                }
            ],
            accepted=interested,
        )
    )
    await session.commit()
    return False

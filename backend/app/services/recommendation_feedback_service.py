"""将图书反馈匹配到最近的推荐记录"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import RecommendationRecord


logger = logging.getLogger(__name__)

RECENT_RECORDS_LIMIT = 20


# 反馈书名的最小匹配长度
_MIN_TITLE_LEN = 2

# 匹配时忽略的装饰字符
_TITLE_DECORATION = str.maketrans("", "", "《》〈〉「」『』()（）[]【】 \t\u3000")


def _normalize_title(title: str) -> str:
    """归一化标题信息"""
    return (title or "").strip().translate(_TITLE_DECORATION).strip()


def title_matches_feedback(book_title: str, stored_title: str) -> bool:
    """判断反馈书名是否命中推荐题名

    Args:
        book_title: 用户反馈的书名
        stored_title: 推荐记录的题名

    Returns:
        布尔结果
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
    """返回可赋给 JSON 列的字典副本"""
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
    """在最近推荐记录中标记接受状态

    Args:
        user_id: 用户标识
        book_title: 书名
        interested: 是否感兴趣
        session: 会话参数

    Returns:
        布尔结果
    """
    bt = (book_title or "").strip()
    if not bt:
        logger.warning("记录推荐反馈时书名为空，已跳过")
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
    """记录反馈并落兜底记录

    Args:
        user_id: 用户标识
        book_title: 书名
        interested: 是否感兴趣
        session: 会话参数

    Returns:
        布尔结果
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

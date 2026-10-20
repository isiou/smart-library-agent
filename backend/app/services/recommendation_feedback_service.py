"""把用户的图书反馈匹配到最近的 RecommendationRecord 行。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import RecommendationRecord


logger = logging.getLogger(__name__)

RECENT_RECORDS_LIMIT = 20


# 短于这个长度的书名本身不足以指认一本书：单字反馈（如「书」）会命中
# 「如何阅读一本书」这类长题名，而调用方取最近 20 条记录里的第一个命中，
# 于是更新错误的推荐记录。
_MIN_TITLE_LEN = 2

# 不携带身份信息的装饰：书名号与分隔符。
_TITLE_DECORATION = str.maketrans("", "", "《》〈〉「」『』()（）[]【】 \t\u3000")


def _normalize_title(title: str) -> str:
    return (title or "").strip().translate(_TITLE_DECORATION).strip()


def title_matches_feedback(book_title: str, stored_title: str) -> bool:
    """用户反馈的书名是否命中推荐列表里的某个题名。

    单纯的包含判断两个方向都太松，所以：

      - 先剥掉装饰，反馈「活着」才能命中库里的「《活着》」；
      - 部分匹配必须是前缀，因为题名习惯从前面缩写（「三体」对应
        「三体Ⅱ·黑暗森林」），裸子串匹配会让单字反馈命中不相干的长题名；
      - 较短的一侧至少要有两个字。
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
    """在最近 N 条记录里给命中且最新的那条推荐置上 accepted。

    更新到行时返回 True。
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
    """记录反馈，并返回它是否命中了已有推荐。

    前端反馈可能来自解析出的推荐文本或更早的消息，因此未必存在对应的
    RecommendationRecord。这种情况下把用户明确的信号存进一条轻量兜底记录，而不是把
    这次点击当成错误。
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

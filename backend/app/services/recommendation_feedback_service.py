"""Match user book feedback to recent RecommendationRecord rows."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import RecommendationRecord


logger = logging.getLogger(__name__)

RECENT_RECORDS_LIMIT = 20


# A title this short cannot identify a book on its own. The feedback "书" used to
# match "如何阅读一本书", and because the caller takes the FIRST match while
# scanning the 20 most recent records, the wrong recommendation was updated.
_MIN_TITLE_LEN = 2

# Decoration that carries no identity: book-title brackets and separators.
_TITLE_DECORATION = str.maketrans("", "", "《》〈〉「」『』()（）[]【】 \t\u3000")


def _normalize_title(title: str) -> str:
    return (title or "").strip().translate(_TITLE_DECORATION).strip()


def title_matches_feedback(book_title: str, stored_title: str) -> bool:
    """True if user feedback title matches a title from a recommendation list.

    Plain containment is too loose in both directions, so:

    * decoration is stripped first, so feedback "活着" matches a stored "《活着》";
    * a partial match must be a *prefix*, because titles get abbreviated from the
      front ("三体" for "三体Ⅱ·黑暗森林") — a bare substring match is what let the
      one-character feedback "书" match "如何阅读一本书";
    * the partial side must be at least two characters.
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
    """Return a list of dict copies suitable for JSON assignment."""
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
    """Set accepted on the most recent matching recommendation (within last N records).

    Returns True if a row was updated.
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
    """Record feedback and return whether it matched an existing recommendation.

    Frontend feedback can arrive from parsed recommendation text or older messages,
    so there may be no matching RecommendationRecord. In that case, keep the
    explicit user signal in a lightweight fallback record instead of treating the
    click as an error.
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

"""Book recommendation tool (local SQLite mode).

Recommendations are recorded so that later user feedback
(``log_recommendation_feedback``) can be matched back to what was suggested.
"""

import random
import re

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import Book, RecommendationRecord
from app.database.session import async_session
from app.tools.common import is_online_mode, like_pattern
from app.utils.context import current_user_id


# Natural-language category names -> DB category values.
CATEGORY_ALIASES = {
    "计算机": "technology",
    "电脑": "technology",
    "编程": "technology",
    "软件": "technology",
    "科幻": "fiction",
    "小说": "fiction",
    "魔幻": "fiction",
    "奇幻": "fiction",
    "科学": "science",
    "数学": "science",
    "物理": "science",
    "化学": "science",
    "历史": "history",
    "古代": "history",
    "近代": "history",
    "文学": "literature",
    "散文": "literature",
    "诗歌": "literature",
    "哲学": "philosophy",
    "思想": "philosophy",
    "艺术": "art",
    "美术": "art",
    "设计": "art",
    "音乐": "art",
}

_MAX_RESULTS = 8


# Split on 和 only when it stands between two term-like runs (>= 2 characters on
# each side). Arabic-style lookarounds ("non-space on both sides") do not help:
# 调和分析 also has non-space neighbours, so it was split into ['调', '分析'].
# Requiring two characters on each side keeps 科幻和计算机 splitting while leaving
# 调和分析 and 和声学 intact.
_CONJUNCTION_RE = re.compile(r"(?<=\S\S)和(?=\S\S)")


def _preference_parts(preferences: str) -> list[str]:
    """Split a preferences string into keywords.

    Explicit separators (、 ，) and 和-as-conjunction are supported. 和 is *not* a
    bare delimiter because it is part of ordinary subject terms: 调和分析 used to
    become ['调', '分析'] and 和声学 became ['声学'], so the tool searched for
    something the user never asked for.
    """
    normalized = preferences.replace("、", ",").replace("，", ",")
    parts: list[str] = []
    for chunk in normalized.split(","):
        parts.extend(_CONJUNCTION_RE.split(chunk) if "和" in chunk else [chunk])
    return [p.strip() for p in parts if p.strip()]


def _keywords_from_preferences(preferences: str) -> list[str]:
    parts = _preference_parts(preferences)
    if parts:
        return parts
    stripped = (preferences or "").strip()
    return [stripped[:120]] if stripped else []


def _resolve_category(text: str) -> str | None:
    """Resolve natural language to a DB category via the alias map."""
    text_lower = text.strip().lower()
    for alias, category in CATEGORY_ALIASES.items():
        if alias in text_lower:
            return category
    return None


async def _fetch_books(query: str, limit: int, *, include_category: bool = True) -> list[Book]:
    """Fetch candidate books, randomly sampled from a wider pool.

    ``include_category=False`` gives the broader title/description-only search
    used as a fallback when the category-aware query returns too few rows.
    Previously two near-identical functions carried these two variants.
    """
    pool = min(max(limit * 8, 24), 400)
    async with async_session() as session:
        stmt = select(Book)
        if query:
            conditions = []
            category = _resolve_category(query) if include_category else None
            if category:
                conditions.append(Book.category == category)
            conditions.append(Book.title.like(like_pattern(query), escape="\\"))
            conditions.append(Book.description.like(like_pattern(query), escape="\\"))
            stmt = stmt.where(or_(*conditions))
        stmt = stmt.order_by(Book.id).limit(pool)
        rows = list((await session.execute(stmt)).scalars().all())

    # Shuffle in Python so the result does not depend on DB-specific RANDOM().
    random.shuffle(rows)
    return rows[:limit]


async def _collect_recommend_books(preferences: str) -> tuple[list[Book], str]:
    """Return ``(books, mode)`` where mode is ``empty_pref`` | ``single`` | ``multi``."""
    prefs = (preferences or "").strip()
    if not prefs:
        return await _fetch_books("", limit=5), "empty_pref"

    parts = _preference_parts(prefs)
    if len(parts) <= 1:
        query = parts[0] if parts else prefs
        books = await _fetch_books(query, limit=_MAX_RESULTS)
        if len(books) < 3:
            books = await _fetch_books(query, limit=_MAX_RESULTS, include_category=False)
        if not books:
            books = await _fetch_books("", limit=6)
        return books, "single"

    # Interleave results per keyword so one dominant keyword cannot crowd others out.
    per_keyword = [await _fetch_books(part, limit=4) for part in parts]
    seen: set[int] = set()
    merged: list[Book] = []
    for i in range(max((len(r) for r in per_keyword), default=0)):
        for books in per_keyword:
            if i < len(books) and books[i].id not in seen:
                seen.add(books[i].id)
                merged.append(books[i])
                if len(merged) >= _MAX_RESULTS:
                    break
        if len(merged) >= _MAX_RESULTS:
            break

    return merged, "multi"


async def _persist_recommendation_record(preferences: str, books: list[Book]) -> None:
    """Record what was recommended so later feedback can be matched to it."""
    user_id = current_user_id.get()
    if not user_id or not books:
        return
    async with async_session() as session:
        session.add(
            RecommendationRecord(
                user_id=user_id,
                query_context=(preferences or "").strip()[:500],
                keywords_used=_keywords_from_preferences(preferences or ""),
                recommended_books=[
                    {
                        "book_id": b.id,
                        "title": b.title,
                        "author": b.author,
                        "category": b.category,
                    }
                    for b in books
                ],
                accepted=None,
            )
        )
        await session.commit()


def _format_books(books: list[Book]) -> str:
    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n"
        f"  {b.description or '暂无简介'}"
        for b in books
    )


@tool
async def recommend_books(preferences: str = "") -> str:
    """
    进行图书推荐，当用户表示“给我推荐一些书”时等使用。
    参数 preferences 为用户偏好关键词或兴趣描述，支持多个用逗号分隔，
    例如“科幻、计算机”表示同时推荐科幻和计算机类书籍。
    preferences 也可以是自然语言描述，如“想学习机器学习”等。
    若用户消息中已包含系统注入的读者画像段落，请从中提炼关键词传入本工具。
    """
    if is_online_mode():
        from app.services.catalog_service import CatalogService

        return await CatalogService.recommend(preferences)

    books, mode = await _collect_recommend_books(preferences)
    if not books:
        if mode == "empty_pref":
            return "暂时没有图书推荐数据"
        if mode == "multi":
            return "没有找到匹配的图书"
        return "暂时没有找到匹配的图书推荐"

    await _persist_recommendation_record(preferences, books)
    return _format_books(books)


book_recommend_tool = recommend_books

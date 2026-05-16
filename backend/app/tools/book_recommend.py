import random

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.config import BOOK_DATA_SOURCE, escape_like
from app.database.models import Book, RecommendationRecord
from app.database.session import async_session
from app.utils.context import current_user_id

# Map natural language category names to DB categories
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


def _preference_parts(preferences: str) -> list[str]:
    return [
        p.strip()
        for p in preferences.replace("、", ",")
        .replace("，", ",")
        .replace("和", ",")
        .split(",")
        if p.strip()
    ]


def _keywords_from_preferences(preferences: str) -> list[str]:
    parts = _preference_parts(preferences)
    if parts:
        return parts
    s = (preferences or "").strip()
    return [s[:120]] if s else []


def _books_to_recommended_json(books: list[Book]) -> list[dict]:
    return [
        {
            "book_id": b.id,
            "title": b.title,
            "author": b.author,
            "category": b.category,
        }
        for b in books
    ]


async def _persist_recommendation_record(preferences: str, books: list[Book]) -> None:
    user_id = current_user_id.get()
    if not user_id or not books:
        return
    prefs = (preferences or "").strip()
    async with async_session() as session:
        session.add(
            RecommendationRecord(
                user_id=user_id,
                query_context=prefs[:500],
                keywords_used=_keywords_from_preferences(preferences or ""),
                recommended_books=_books_to_recommended_json(books),
                accepted=None,
            )
        )
        await session.commit()


async def _fetch_raw_fallback(query: str, limit: int = 5):
    """Broader search: title/description LIKE only, no category match."""
    pool = min(max(limit * 8, 24), 400)
    async with async_session() as session:
        stmt = (
            select(Book)
            .where(
                or_(
                    Book.title.like(f"%{escape_like(query)}%", escape="\\"),
                    Book.description.like(f"%{escape_like(query)}%", escape="\\"),
                )
            )
            .order_by(Book.id)
            .limit(pool)
        )
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        random.shuffle(rows)
        return rows[:limit]


async def _fetch_raw(query: str, limit: int = 5):
    """Fetch raw Book objects (randomized order via Python shuffle, DB-portable)."""
    pool = min(max(limit * 8, 24), 400)
    async with async_session() as session:
        stmt = select(Book)
        if query:
            cat = _resolve_category(query)
            conditions = []
            if cat:
                conditions.append(Book.category == cat)
            conditions.append(Book.title.like(f"%{escape_like(query)}%", escape="\\"))
            conditions.append(
                Book.description.like(f"%{escape_like(query)}%", escape="\\")
            )
            stmt = stmt.where(or_(*conditions))
        stmt = stmt.order_by(Book.id).limit(pool)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        random.shuffle(rows)
        return rows[:limit]


async def _collect_recommend_books(preferences: str) -> tuple[list[Book], str]:
    """Return (books, mode) where mode is '' | 'empty_pref' | 'single' | 'multi'."""
    prefs = (preferences or "").strip()
    if not prefs:
        books = await _fetch_raw("", limit=5)
        if not books:
            books = await _fetch_raw("", limit=5)
        return books, "empty_pref"

    parts = _preference_parts(prefs)
    if len(parts) <= 1:
        query = parts[0] if parts else prefs
        books = await _fetch_raw(query, limit=8)
        if len(books) < 3:
            books = await _fetch_raw_fallback(query, limit=8)
        if not books:
            books = await _fetch_raw("", limit=6)
        return books, "single"

    pref_results = [await _fetch_raw(pref, limit=4) for pref in parts]
    seen: set[int] = set()
    results: list[Book] = []
    max_idx = max((len(r) for r in pref_results), default=0)
    for i in range(max_idx):
        for books in pref_results:
            if i < len(books) and books[i].id not in seen:
                seen.add(books[i].id)
                results.append(books[i])
                if len(results) >= 8:
                    break
        if len(results) >= 8:
            break

    return results, "multi"


@tool
async def recommend_books(preferences: str = "") -> str:
    """
    进行图书推荐，当用户表示“给我推荐一些书”时等使用。
    参数 preferences 为用户偏好关键词或兴趣描述，支持多个用逗号分隔，
    例如“科幻、计算机”表示同时推荐科幻和计算机类书籍。
    preferences 也可以是自然语言描述，如“想学习机器学习”等。
    若用户未有明确偏好提出时可使用 get_my_preferences 工具获取用户画像信息并传入本工具进行推荐。
    """

    if BOOK_DATA_SOURCE == "online":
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


def _resolve_category(text: str) -> str | None:
    """Resolve natural language to DB category via alias map."""
    text_lower = text.strip().lower()
    for alias, cat in CATEGORY_ALIASES.items():
        if alias in text_lower:
            return cat
    return None


def _format_books(books) -> str:
    lines = []
    for b in books:
        lines.append(
            f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n"
            f"  {b.description or '暂无简介'}"
        )
    return "\n".join(lines)


book_recommend_tool = recommend_books

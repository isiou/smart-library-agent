from langchain_core.tools import tool
from sqlalchemy import func, or_, select

from app.config import escape_like
from app.database.models import Book
from app.database.session import async_session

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


@tool
async def recommend_books(preferences: str = "") -> str:
    """推荐图书。参数 preferences 为用户偏好关键词或兴趣描述，支持多个用逗号分隔，
    例如「科幻、计算机」表示同时推荐科幻和计算机类书籍。
    preferences 也可以是自然语言描述，如「想学习机器学习」。"""
    if not preferences:
        return await _fetch_books("")

    # Split multiple preferences and search each
    parts = [
        p.strip()
        for p in preferences.replace("、", ",")
        .replace("，", ",")
        .replace("和", ",")
        .split(",")
        if p.strip()
    ]
    if len(parts) <= 1:
        books = await _fetch_raw(preferences, limit=8)
        # If results are sparse, try broader search (drop category aliasing)
        if len(books) < 3:
            books = await _fetch_raw_fallback(preferences, limit=8)
        if not books:
            books = await _fetch_raw("", limit=6)
        if not books:
            return "暂时没有找到匹配的图书推荐。"
        return _format_books(books)

    # Query all preferences, interleave results for fairness
    pref_results = [await _fetch_raw(pref, limit=4) for pref in parts]
    seen = set()
    results = []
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

    if not results:
        return "没有找到匹配的图书。"
    return _format_books(results)


def _resolve_category(text: str) -> str | None:
    """Resolve natural language to DB category via alias map."""
    text_lower = text.strip().lower()
    for alias, cat in CATEGORY_ALIASES.items():
        if alias in text_lower:
            return cat
    return None


async def _fetch_raw_fallback(query: str, limit: int = 5):
    """Broader search: title/description LIKE only, no category match."""
    async with async_session() as session:
        stmt = (
            select(Book)
            .where(
                or_(
                    Book.title.like(f"%{escape_like(query)}%", escape="\\"),
                    Book.description.like(f"%{escape_like(query)}%", escape="\\"),
                )
            )
            .order_by(func.random())
            .limit(limit)
        )
        result = await session.execute(stmt)
        return result.scalars().all()


async def _fetch_raw(query: str, limit: int = 5):
    """Fetch raw Book objects."""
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
        stmt = stmt.order_by(func.random()).limit(limit)
        result = await session.execute(stmt)
        return result.scalars().all()


async def _fetch_books(query: str) -> str:
    books = await _fetch_raw(query)
    if not books:
        books = await _fetch_raw("")
    if not books:
        return "暂时没有图书推荐数据。"
    return _format_books(books)


def _format_books(books) -> str:
    lines = []
    for b in books:
        lines.append(
            f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n"
            f"  {b.description or '暂无简介'}"
        )
    return "\n".join(lines)


book_recommend_tool = recommend_books

"""图书推荐工具（本地 SQLite 模式）。

推荐结果会落库，`log_recommendation_feedback` 的反馈才能回到具体是哪一次推荐。
"""

import random
import re

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import Book, RecommendationRecord
from app.database.session import async_session
from app.tools.common import is_online_mode, like_pattern
from app.utils.context import current_user_id


# 自然语言分类名 -> 数据库里的分类取值。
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


# 「和」只有两侧都是两字以上的词段时才当连接词切开。只看两侧非空白不够：
# 「调和分析」的两侧也非空白，会被切成 ['调', '分析']。要求两侧各至少两个字，
# 「科幻和计算机」能切开，「调和分析」与「和声学」保持完整。
_CONJUNCTION_RE = re.compile(r"(?<=\S\S)和(?=\S\S)")


def _preference_parts(preferences: str) -> list[str]:
    """把偏好串切成关键词。

    支持显式分隔符（、 ，）与作为连接词的「和」。「和」不能当裸分隔符：它是
    「调和分析」「和声学」这类主题词的组成部分，按单字切开就等于去检索用户没问过
    的东西。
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
    """按别名表把自然语言分类名解析成数据库里的分类取值。"""
    text_lower = text.strip().lower()
    for alias, category in CATEGORY_ALIASES.items():
        if alias in text_lower:
            return category
    return None


async def _fetch_books(query: str, limit: int, *, include_category: bool = True) -> list[Book]:
    """取候选图书：从更大的池子里随机抽样。

    `include_category=False` 是只按题名与简介的宽匹配，供带分类的查询命中太少时兜底。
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

    # 在 Python 里打乱，结果不依赖各家数据库的 RANDOM() 实现。
    random.shuffle(rows)
    return rows[:limit]


async def _collect_recommend_books(preferences: str) -> tuple[list[Book], str]:
    """返回 `(books, mode)`，`mode` 取 `empty_pref` | `single` | `multi`。"""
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

    # 按关键词轮流取结果，避免一个高频关键词把其他词的候选挤掉。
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
    """记录本次推荐了哪些书，后续反馈才能对回到这一次。"""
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
    用途：根据主题或阅读偏好推荐图书馆馆藏。
    适用场景：用户主动请求荐书，或希望按兴趣、主题、学习目标筛选图书。
    参数：preferences 为简短关键词或偏好描述；多个方向用逗号、顿号或“和”分隔，例如“科幻、计算机”。
    个性化：若当前消息包含系统提供的读者画像，可提炼相关偏好；不得声称读取未提供的个人信息。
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

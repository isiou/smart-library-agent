"""图书推荐工具：本地 SQLite 与在线 OPAC 共用同一个工具入口。

推荐结果会落库，`log_recommendation_feedback` 的反馈才能回到具体是哪一次推荐。
在线模式的书目没有本地 Book.id，推荐记录里的 book_id 存 marc_no，反馈仍按书名匹配。
"""

import asyncio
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


async def _persist_recommendation_record(preferences: str, books: list[dict]) -> None:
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
                recommended_books=books,
                accepted=None,
            )
        )
        await session.commit()


def _local_entries(books: list[Book]) -> list[dict]:
    return [
        {
            "book_id": b.id,
            "title": b.title,
            "author": b.author,
            "category": b.category,
            "source": "db",
        }
        for b in books
    ]


def _format_books(books: list[Book]) -> str:
    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n"
        f"  {b.description or '暂无简介'}"
        for b in books
    )


def _format_online_books(books: list) -> str:
    return "\n".join(
        f"- 《{item.title}》 作者: {item.author or '未知'} "
        f"| 出版年: {item.pub_year or '未知'} "
        f"| 出版社: {item.publisher or '未知'} "
        f"| 索书号: {item.call_no or '未知'} "
        f"| marc_no: {item.marc_no}"
        for item in books
    )


async def _collect_online_books(preferences: str) -> tuple[list, str]:
    """在线推荐：按关键词并发检索，失败一个不拖垮其它关键词。"""
    from app.services.catalog_service import CatalogError, CatalogService

    parts = _preference_parts(preferences)
    empty_pref = not parts
    if empty_pref:
        # OPAC 没有“浏览全部”接口；用近期入藏作为无偏好时的兜底，并明确标注。
        result = await CatalogService.search_books(
            "图书",
            field="any",
            page_size=_MAX_RESULTS,
            sort_field="cata_date",
        )
        return result.items, "empty_pref"

    tasks = [CatalogService.search_books(part, field="any", page_size=6) for part in parts[:_MAX_RESULTS]]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    seen: set[str] = set()
    merged: list = []
    failures: list[CatalogError] = []
    for result in results:
        if isinstance(result, BaseException):
            if isinstance(result, CatalogError):
                failures.append(result)
            continue
        for item in result.items:
            if item.marc_no in seen:
                continue
            seen.add(item.marc_no)
            merged.append(item)
            if len(merged) >= _MAX_RESULTS:
                break
        if len(merged) >= _MAX_RESULTS:
            break

    if not merged and failures:
        raise failures[0]
    return merged, "multi" if len(parts) > 1 else "single"


def _online_entries(books: list) -> list[dict]:
    return [
        {
            "book_id": item.marc_no,
            "title": item.title,
            "author": item.author,
            "category": item.category,
            "source": "opac",
        }
        for item in books
    ]


@tool
async def recommend_books(preferences: str = "") -> str:
    """用途：根据主题或阅读偏好推荐书目。
    适用：用户主动请求荐书，或希望按兴趣、主题、学习目标筛选图书。
    不适用：只查某一本已知书名用 search_books 或 get_book_detail。
    参数：preferences 为简短关键词或偏好描述；多个方向用逗号、顿号或「和」分隔（如「科幻、计算机」）。
    返回：最多 8 本候选，含标题、作者、分类与推荐理由所需信息。
    边界：在线模式从 OPAC 实时检索，空偏好时给出按入藏日期排序的目录候选；不得声称读取未提供的个人信息。
    """
    if is_online_mode():
        from app.services.catalog_service import CatalogError

        try:
            books, mode = await _collect_online_books(preferences)
        except CatalogError as exc:
            return str(exc)
        if not books:
            if mode == "empty_pref":
                return "在线目录暂时没有可取回的推荐数据"
            return "没有找到匹配的在线书目"
        await _persist_recommendation_record(preferences, _online_entries(books))
        if mode == "empty_pref":
            return "在线目录候选（按入藏日期排序）：\n" + _format_online_books(books)
        return _format_online_books(books)

    books, mode = await _collect_recommend_books(preferences)
    if not books:
        if mode == "empty_pref":
            return "暂时没有图书推荐数据"
        if mode == "multi":
            return "没有找到匹配的图书"
        return "暂时没有找到匹配的图书推荐"

    await _persist_recommendation_record(preferences, _local_entries(books))
    return _format_books(books)


book_recommend_tool = recommend_books

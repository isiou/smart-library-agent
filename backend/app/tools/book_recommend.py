"""图书推荐工具：本地 SQLite 与在线 OPAC 共用入口，推荐结果落库供反馈回查。"""

import asyncio
import random
import re

from langchain_core.tools import tool
from sqlalchemy import func, or_, select

from app.database.models import Book, RecommendationRecord
from app.database.session import async_session
from app.tools.arguments import clamp_int, clean_text, tool_guard
from app.tools.common import (
    is_online_mode,
    online_card_items,
    publish_books_card,
    status_label,
)
from app.utils.context import current_user_id
from app.utils.sql import like_pattern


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

# 自然语言词到中图法分类前缀的映射，一个词可对应多个前缀。
CATEGORY_PREFIXES = {
    "计算机": ("TP",),
    "电脑": ("TP",),
    "编程": ("TP",),
    "软件": ("TP",),
    "科幻": ("I",),
    "小说": ("I",),
    "魔幻": ("I",),
    "奇幻": ("I",),
    "文学": ("I",),
    "散文": ("I",),
    "诗歌": ("I",),
    "科学": ("N", "O"),
    "数学": ("O1",),
    "物理": ("O4",),
    "化学": ("O6",),
    "历史": ("K",),
    "古代": ("K",),
    "近代": ("K",),
    "哲学": ("B",),
    "思想": ("B",),
    "艺术": ("J",),
    "美术": ("J",),
    "设计": ("J",),
    "音乐": ("J",),
    "经济": ("F",),
    "法律": ("D",),
    "教育": ("G",),
    "语言": ("H",),
    "医学": ("R",),
}

_MAX_RESULTS = 8
#: 偏好拆词上限，语义对齐 `book_search_service._MAX_QUERY_TERMS`。
_MAX_QUERY_TERMS = 8

_ONLINE_PAGE_SIZE = 10
_ONLINE_CONCURRENCY = 3
_ONLINE_RETRY_DELAY_SECONDS = 0.2
_NON_BOOK_DOC_TYPES = ("期刊", "报纸", "杂志")

# 卡片已经在界面上呈现完整字段，模型再把它们抄一遍只会造成重复。
_RECOMMEND_CARD_NOTE = (
    "\n\n（以上书目已由界面以卡片呈现，回答中概括推荐方向与理由即可，不要逐条复述书名与作者。）"
)

# 「和」仅在两侧都是两字以上词段时当连接词切开，避免拆散「调和分析」这类主题词。
_CONJUNCTION_RE = re.compile(r"(?<=\S\S)和(?=\S\S)")


def _preference_parts(preferences: str) -> list[str]:
    """把偏好串按分隔符与连接词「和」切成关键词，条数设上限。"""
    normalized = preferences.replace("、", ",").replace("，", ",")
    parts: list[str] = []
    for chunk in normalized.split(","):
        parts.extend(_CONJUNCTION_RE.split(chunk) if "和" in chunk else [chunk])
    return [p.strip() for p in parts if p.strip()][:_MAX_QUERY_TERMS]


def _keywords_from_preferences(preferences: str) -> list[str]:
    """提取偏好关键词；拆词无结果时退回整串截断。"""
    parts = _preference_parts(preferences)
    if parts:
        return parts
    stripped = (preferences or "").strip()
    return [stripped[:120]] if stripped else []


def _resolve_category(text: str) -> str | None:
    """按别名表把自然语言分类名解析成种子数据的英文分类取值。"""
    text_lower = text.strip().lower()
    for alias, category in CATEGORY_ALIASES.items():
        if alias in text_lower:
            return category
    return None


def _category_conditions(text: str) -> list:
    """返回分类条件：英文种子值精确匹配 + 中图法前缀匹配，去重后 OR。"""
    text_lower = text.strip().lower()
    conditions: list = []
    legacy = _resolve_category(text)
    if legacy:
        conditions.append(Book.category == legacy)

    prefixes: set[str] = set()
    for alias, values in CATEGORY_PREFIXES.items():
        if alias in text_lower:
            prefixes.update(values)
    conditions.extend(Book.category.like(f"{prefix}%") for prefix in sorted(prefixes))
    return conditions


async def _fetch_books(query: str, limit: int, *, include_category: bool = True) -> list[Book]:
    """取候选图书：从更大的池子里随机抽样。"""
    pool = min(max(limit * 8, 24), 400)
    async with async_session() as session:
        stmt = select(Book)
        if query:
            conditions = []
            if include_category:
                conditions.extend(_category_conditions(query))
            conditions.append(Book.title.like(like_pattern(query), escape="\\"))
            conditions.append(Book.description.like(like_pattern(query), escape="\\"))
            stmt = stmt.where(or_(*conditions))
            stmt = stmt.order_by(Book.id).limit(pool)
            rows = list((await session.execute(stmt)).scalars().all())
        else:
            # 随机 id 起点取段，不足时从开头环绕补齐，避免恒取最小 id。
            max_id = await session.scalar(select(func.max(Book.id))) or 0
            if max_id <= 0:
                rows = []
            else:
                start = random.randint(1, max_id)
                rows = list(
                    (await session.execute(stmt.where(Book.id >= start).order_by(Book.id).limit(pool)))
                    .scalars()
                    .all()
                )
                remaining = pool - len(rows)
                if remaining > 0:
                    rows.extend(
                        (
                            await session.execute(
                                stmt.where(Book.id < start).order_by(Book.id).limit(remaining)
                            )
                        )
                        .scalars()
                        .all()
                    )

    # 在 Python 里打乱，结果不依赖各家数据库的 RANDOM() 实现。
    random.shuffle(rows)
    return rows[:limit]


async def _collect_recommend_books(preferences: str, limit: int) -> tuple[list[Book], str]:
    """返回 `(books, mode)`，`mode` 取 `empty_pref` | `single` | `multi`。"""
    prefs = (preferences or "").strip()
    if not prefs:
        return await _fetch_books("", limit=limit), "empty_pref"

    parts = _preference_parts(prefs)
    if len(parts) <= 1:
        query = parts[0] if parts else prefs
        books = await _fetch_books(query, limit=limit)
        if len(books) < 3:
            books = await _fetch_books(query, limit=limit, include_category=False)
        if not books:
            books = await _fetch_books("", limit=limit)
        return books[:limit], "single"

    # 按关键词轮流取结果，避免一个高频关键词把其他词的候选挤掉。
    per_keyword = [await _fetch_books(part, limit=max(4, limit // 2)) for part in parts]
    seen: set[int] = set()
    merged: list[Book] = []
    for i in range(max((len(r) for r in per_keyword), default=0)):
        for books in per_keyword:
            if i < len(books) and books[i].id not in seen:
                seen.add(books[i].id)
                merged.append(books[i])
                if len(merged) >= limit:
                    break
        if len(merged) >= limit:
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
    """把本地书目转成推荐记录条目。"""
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


def _local_card_items(books: list[Book]) -> list[dict]:
    """把本地书目转成书目卡片字段。"""
    return [
        {
            "book_id": b.id,
            "marc_no": b.marc_no or None,
            "title": b.title,
            "author": b.author or None,
            "category": b.category or None,
            "call_no": b.call_no or None,
            "year": None,
            "publisher": b.publisher or None,
            "status": status_label(b.status) if b.status else None,
            "location": None,
            "source": "db",
            "holdings": [],
            "holdings_total": 0,
        }
        for b in books
    ]


def _format_books(books: list[Book]) -> str:
    """把本地书目格式化为给模型的文本列表。"""
    return "\n".join(
        f"- 《{b.title}》 作者: {b.author or '未知'} | 分类: {b.category or '未分类'}\n"
        f"  {b.description or '暂无简介'}"
        for b in books
    )


def _format_online_books_for_recommend(books: list) -> str:
    """把在线书目格式化为给模型的文本列表。"""
    return "\n".join(
        f"- 《{item.title}》 作者: {item.author or '未知'} "
        f"| 出版年: {item.pub_year or '未知'} "
        f"| 出版社: {item.publisher or '未知'} "
        f"| 索书号: {item.call_no or '未知'} "
        f"| marc_no: {item.marc_no}"
        for item in books
    )


def _is_book_item(item) -> bool:
    """荐书只保留图书；OPAC 的检索结果会混入期刊与报纸。"""
    doc_type = (getattr(item, "doc_type", "") or "").strip()
    return not any(kind in doc_type for kind in _NON_BOOK_DOC_TYPES)


async def _collect_online_books(preferences: str, limit: int) -> tuple[list, str]:
    """在线推荐：按入藏日期检索，过滤期刊/报纸，并对超时做一次重试。"""
    from app.services.catalog_service import (
        CatalogError,
        CatalogService,
        CatalogUnavailableError,
    )

    async def search(part: str):
        try:
            return await CatalogService.search_books(
                part,
                field="any",
                page_size=_ONLINE_PAGE_SIZE,
                sort_field="cata_date",
            )
        except CatalogUnavailableError:
            # 外部目录的瞬时超时很常见；一次短延迟重试比让模型改用别的工具更可靠。
            await asyncio.sleep(_ONLINE_RETRY_DELAY_SECONDS)
            return await CatalogService.search_books(
                part,
                field="any",
                page_size=_ONLINE_PAGE_SIZE,
                sort_field="cata_date",
            )

    def collect(results: list, failures: list[CatalogError]) -> list:
        seen: set[str] = set()
        merged: list = []
        for result in results:
            if isinstance(result, BaseException):
                if isinstance(result, CatalogError):
                    failures.append(result)
                continue
            for item in result.items:
                if not _is_book_item(item) or item.marc_no in seen:
                    continue
                seen.add(item.marc_no)
                merged.append(item)
                if len(merged) >= limit:
                    return merged
        return merged

    parts = _preference_parts(preferences)
    if not parts:
        # OPAC 没有“浏览全部”接口；用近期入藏作为无偏好时的兜底，并明确标注。
        result = await search("图书")
        return [item for item in result.items if _is_book_item(item)][:limit], "empty_pref"

    # 限制同时发出的请求数：OPAC 是外部单库，并发过高时更容易超时或返回空响应。
    semaphore = asyncio.Semaphore(_ONLINE_CONCURRENCY)

    async def limited(part: str):
        async with semaphore:
            return await search(part)

    tasks = [limited(part) for part in parts[:_MAX_QUERY_TERMS]]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    failures: list[CatalogError] = []
    merged = collect(results, failures)

    if not merged and failures:
        # 拆分片段全部失败时，用完整偏好做最后一次尝试。
        try:
            fallback = await search(preferences.strip())
        except CatalogError:
            raise failures[0] from None
        merged = collect([fallback], failures)
        if not merged:
            raise failures[0]

    return merged, "multi" if len(parts) > 1 else "single"


def _online_entries(books: list) -> list[dict]:
    """把在线书目转成推荐记录条目，book_id 存 marc_no。"""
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
@tool_guard("图书推荐暂时不可用，请稍后重试。")
async def recommend_books(preferences: str = "", limit: int = 8) -> str:
    """
    工具作用：根据主题或阅读偏好推荐馆藏图书。
    使用条件：读者主动请求荐书，或希望按兴趣、主题、学习目标筛选图书时调用。只查某一本已知书名时改用 `search_books` 或 `get_book_detail`。
    参数与可选：`preferences` 为可选偏好描述，使用简短关键词；多个方向用逗号、顿号或“和”分隔，例如“科幻、计算机”。留空时返回近期入藏候选；`limit` 为返回条数，范围 1–20，默认 8。
    返回值：返回不超过 `limit` 本候选。本地模式每本含题名、作者、分类与简介；在线模式每本含题名、作者、出版年、出版社、索书号与书目记录号。推荐记录会写入推荐历史。
    失败与边界：在线模式从 OPAC 实时检索，按入藏日期排序并排除期刊与报纸；不得声称读取未提供的个人信息，不承诺本地可借状态。
    """
    preferences = clean_text(preferences, max_chars=200)
    limit = clamp_int(limit, default=_MAX_RESULTS, minimum=1, maximum=20)

    if is_online_mode():
        from app.services.catalog_service import CatalogError

        try:
            books, mode = await _collect_online_books(preferences, limit)
        except CatalogError as exc:
            return str(exc)
        if not books:
            if mode == "empty_pref":
                return "在线目录暂时没有可取回的推荐数据。请稍后重试。"
            return "没有找到匹配的在线书目。可以更换关键词再试。"
        await _persist_recommendation_record(preferences, _online_entries(books))
        text = "在线目录候选（按入藏日期排序）：\n" + _format_online_books_for_recommend(books)
        if publish_books_card("recommend", online_card_items(books)):
            text += _RECOMMEND_CARD_NOTE
        return text

    books, mode = await _collect_recommend_books(preferences, limit)
    if not books:
        if mode == "empty_pref":
            return "暂时没有图书推荐数据。请稍后重试。"
        if mode == "multi":
            return "没有找到匹配的图书。可以更换关键词再试。"
        return "暂时没有找到匹配的图书推荐。可以更换关键词再试。"

    await _persist_recommendation_record(preferences, _local_entries(books))
    text = _format_books(books)
    if publish_books_card("recommend", _local_card_items(books)):
        text += _RECOMMEND_CARD_NOTE
    return text

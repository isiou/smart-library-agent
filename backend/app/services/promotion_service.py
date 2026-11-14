"""阅读推广智能体：基于真实馆藏事实生成推广内容。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book, BorrowingRecord, ReadingPromotion
from app.prompts.promotion_prompt import PROMPTS, SYSTEM
from app.services import book_search_service
from app.services.document_service import generate_text
from app.utils.executors import run_llm
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)

# 三种产出类型
KIND_REVIEW = "review"  # 书评
KIND_RECOMMENDATION = "recommendation"  # 荐书文案 / 书单导读
KIND_ACTIVITY = "activity"  # 阅读活动策划

KINDS = (KIND_REVIEW, KIND_RECOMMENDATION, KIND_ACTIVITY)

# FTS5 trigram 对不足 3 字的查询不生效，与 book_search_service._FTS_MIN_CHARS 同一口径。
_FTS_MIN_CHARS = 3


@dataclass
class PromotionResult:
    """一次阅读推广生成的产物。"""

    kind: str
    title: str
    content: str
    book_title: str | None
    provider: str

    def to_dict(self) -> dict:
        """转成可序列化字典。"""
        return {
            "kind": self.kind,
            "title": self.title,
            "content": self.content,
            "book_title": self.book_title,
            "provider": self.provider,
        }


async def _book_context(session: AsyncSession, book_title: str) -> tuple[dict, int]:
    """取该题名的真实馆藏事实与借阅次数。"""
    stripped = (book_title or "").strip()
    book = None
    if len(stripped) >= _FTS_MIN_CHARS:
        # 只取题名包含检索词的候选，窗口取小值即可。
        matches, _total = await book_search_service.search_page(session, stripped, limit=5)
        lowered = stripped.lower()
        book = next((item for item in matches if lowered in (item.title or "").lower()), None)
    if book is None:
        result = await session.execute(
            select(Book).where(Book.title.ilike(like_pattern(stripped), escape="\\")).limit(1)
        )
        book = result.scalar_one_or_none()
    if book is None:
        return {"title": book_title, "found": False}, 0

    borrows = (
        await session.execute(
            select(func.count(BorrowingRecord.id)).where(BorrowingRecord.book_id == book.id)
        )
    ).scalar() or 0

    return (
        {
            "found": True,
            "title": book.title,
            "author": book.author,
            "publisher": book.publisher,
            "category": book.category,
            "description": book.description,
            "call_no": book.call_no,
            "status": book.status,
        },
        borrows,
    )


def _render_book_block(book: dict, borrows: int) -> str:
    """把馆藏事实渲染成提示词里的书目块。"""
    if not book.get("found"):
        return (
            f"书名：{book['title']}\n"
            "（注意：该书名未在馆藏中检索到。请只依据书名本身写作，"
            "不要编造作者、出版社或内容细节，并在结尾提示读者以馆藏检索结果为准。）"
        )
    lines = [f"书名：{book['title']}"]
    for label, key in (
        ("作者", "author"),
        ("出版社", "publisher"),
        ("分类", "category"),
        ("索书号", "call_no"),
        ("馆藏状态", "status"),
        ("馆藏简介", "description"),
    ):
        if book.get(key):
            lines.append(f"{label}：{book[key]}")
    lines.append(f"馆藏借阅次数：{borrows}")
    return "\n".join(lines)


async def run_generate(
    session: AsyncSession,
    *,
    book_title: str,
    kind: str = KIND_REVIEW,
    provider: str = "",
    extra: str = "",
) -> PromotionResult:
    """基于真实馆藏数据生成一份推广产物。

    Args:
        session: 数据库会话，等待 LLM 前会先结束读事务。
        book_title: 目标书名。
        kind: 产出类型，取 `KINDS` 之一。
        provider: LLM provider，留空用默认配置。
        extra: 补充写作要求。

    Raises:
        ValueError: kind 不在支持范围内。
    """
    kind = (kind or KIND_REVIEW).strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, got {kind!r}")

    book, borrows = await _book_context(session, book_title)
    block = _render_book_block(book, borrows)
    if extra.strip():
        block += f"\n\n补充要求：{extra.strip()}"
    # 书目标量与借阅次数已经取成纯数据；结束读事务后再等 LLM。
    await session.commit()

    prompt = SYSTEM + "\n" + PROMPTS[kind]
    content = await run_llm(generate_text, prompt, block, provider=provider, timeout=120)

    title = book.get("title") or book_title
    if kind == KIND_REVIEW:
        heading = f"《{title}》书评"
    elif kind == KIND_RECOMMENDATION:
        heading = f"荐书：《{title}》"
    else:
        heading = f"读书会策划：《{title}》"

    return PromotionResult(
        kind=kind,
        title=heading,
        content=content,
        book_title=book.get("title") or book_title,
        provider=provider or "",
    )


async def save_promotion(
    session: AsyncSession,
    result: PromotionResult,
    *,
    user_id: int | None = None,
) -> ReadingPromotion:
    """把生成产物落库并返回刷新后的行。"""
    row = ReadingPromotion(
        kind=result.kind,
        book_title=result.book_title,
        title=result.title,
        content=result.content,
        provider=result.provider or None,
        created_by=user_id,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row

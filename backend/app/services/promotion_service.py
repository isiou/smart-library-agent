"""阅读推广智能体（Tier 1.1）。

对应赛题方向「（三）1 阅读推广智能体：自动生成书评、策划阅读活动」与
「（四）2 AIGC 阅读推广内容创作（书评、荐书视频、播客等）」。

生成能力本身很便宜——`document_service.generate_text` 已经能调用 DeepSeek/Ollama。
这一层负责的是把馆藏事实喂给生成过程：先取书目元数据与借阅热度，再让模型基于
真实馆藏写作，而不是凭空编书。

底层 LLM 调用是同步阻塞的，本模块用 `app.utils.executors.run_llm` 下放到 LLM
专用线程池，所以 `run_generate` 对外是协程。
"""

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
from app.utils.sql import escape_like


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
    kind: str
    title: str
    content: str
    book_title: str | None
    provider: str

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "content": self.content,
            "book_title": self.book_title,
            "provider": self.provider,
        }


async def _book_context(session: AsyncSession, book_title: str) -> tuple[dict, int]:
    """取该题名的真实馆藏事实，外加它的借阅次数。

    题名 ≥3 字时优先走 `book_search_service.search_page()` 的 FTS 路径：45 万行
    上的 `ILIKE '%题名%'` 是全表扫描（实测上百毫秒），FTS 只要几毫秒。FTS 命中里
    只接受题名确实包含检索词的条目 —— search_page 跨 5 个字段匹配，作者命中的
    书会把别人的书目事实当成这个「书名」喂给写作模型；没有题名命中（或题名
    不足 3 字、FTS 未就绪）时保留原 ILIKE 兜底，行为与之前一致（同样 LIMIT 1）。
    """
    stripped = (book_title or "").strip()
    book = None
    if len(stripped) >= _FTS_MIN_CHARS:
        # 取前几个 FTS 候选里题名包含检索词的第一个；窗口取小值即可，
        # 前几个都没有题名命中时 ILIKE 兜底也找不到。
        matches, _total = await book_search_service.search_page(session, stripped, limit=5)
        lowered = stripped.lower()
        book = next((item for item in matches if lowered in (item.title or "").lower()), None)
    if book is None:
        result = await session.execute(
            select(Book).where(Book.title.ilike(f"%{escape_like(stripped)}%", escape="\\")).limit(1)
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
    """基于真实馆藏数据生成一份推广产物。"""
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

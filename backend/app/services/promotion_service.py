"""阅读推广智能体（Tier 1.1）。

赛题方向「（三）1 阅读推广智能体：自动生成书评、策划阅读活动」与
「（四）2 AIGC 阅读推广内容创作（书评、荐书视频、播客等）」。

生成能力本身很便宜——``document_service.generate_text`` 已经能调用 DeepSeek/Ollama。
这一层负责的是**把馆藏事实喂给生成过程**：先取书目元数据与借阅热度，再让模型基于
真实馆藏写作，而不是凭空编书。这也是本项目区别于"直接问大模型"的地方。

Blocking by design (LLM calls); routers/tools run it via ``asyncio.to_thread``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book, BorrowingRecord, ReadingPromotion
from app.services.document_service import generate_text


logger = logging.getLogger(__name__)

# 三种产出类型
KIND_REVIEW = "review"  # 书评
KIND_RECOMMENDATION = "recommendation"  # 荐书文案 / 书单导读
KIND_ACTIVITY = "activity"  # 阅读活动策划

KINDS = (KIND_REVIEW, KIND_RECOMMENDATION, KIND_ACTIVITY)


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


_SYSTEM = (
    "你是嘉庚学院图书馆的阅读推广馆员，擅长写出让大学生真正想读的介绍文字。\n"
    "写作要求：\n"
    "- 使用简体中文，语言自然、有温度，避免空泛套话与营销腔。\n"
    "- **只使用提供的馆藏信息**：书名、作者、出版社、分类、简介、索书号、馆藏状态与借阅次数。"
    "缺少的信息不要编造，尤其不要虚构 ISBN、获奖记录、销量、评分或名人评价。\n"
    "- 不要编造书中的具体情节或原句引用；如需概括主题，用「本书围绕…展开」这类稳妥表述。\n"
    "- 输出 Markdown，段落之间留空行，书名用《》包裹。\n"
)

_PROMPTS = {
    KIND_REVIEW: (
        "请为下面这本馆藏图书写一篇 300-500 字的书评。\n"
        "结构：一个能引起共鸣的开头 → 这本书在讲什么 → 它适合什么样的读者 → 一句克制的推荐语。\n"
        "不要写成内容简介的堆砌，要有判断和观点。"
    ),
    KIND_RECOMMENDATION: (
        "请为下面这本馆藏图书写一段 150-250 字的荐书文案，用于图书馆公众号推送。\n"
        "要求：开头一句话抓住注意力，中间讲清价值，结尾给出明确的行动指引"
        "（索书号/如何借阅；没有具体架位信息时提示以馆藏检索为准，不要编造位置）。"
    ),
    KIND_ACTIVITY: (
        "请围绕下面的馆藏图书策划一场 60-90 分钟的校园读书会，输出一份可执行的策划案。\n"
        "必须包含：活动主题与一句话定位、目标人群、场地与物料需求、"
        "**分环节流程表（含时间分配）**、3-5 个讨论问题、暖场破冰设计、预期产出与延伸阅读方向"
        "（不要编造具体书名）。\n"
        "讨论问题要具体到这本书，不要放之四海而皆准的空问题。"
    ),
}


async def _book_context(session: AsyncSession, book_title: str) -> tuple[dict, int]:
    """取该题名的真实馆藏事实，外加它的借阅次数。"""
    result = await session.execute(select(Book).where(Book.title.ilike(f"%{book_title.strip()}%")).limit(1))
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
    import asyncio

    kind = (kind or KIND_REVIEW).strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, got {kind!r}")

    book, borrows = await _book_context(session, book_title)
    block = _render_book_block(book, borrows)
    if extra.strip():
        block += f"\n\n补充要求：{extra.strip()}"

    prompt = _SYSTEM + "\n" + _PROMPTS[kind]
    content = await asyncio.to_thread(generate_text, prompt, block, provider=provider)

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

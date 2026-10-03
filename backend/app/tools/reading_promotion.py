"""阅读推广智能体工具（Tier 1.1）。

A tool wrapper around :mod:`app.services.promotion_service`, so the chat agent can
generate 书评 / 荐书文案 / 读书会策划 on request.

Design notes:
  * It opens its **own** DB session (``async_session``) rather than taking one from the
    request. Tools run inside the agent's task graph, which is not guaranteed to share
    the router's session, and reaching for a request-scoped session from here caused
    cross-task surprises in the memory tools historically.
  * The result is persisted so the frontend can list past promotions, and the tool
    returns a short confirmation to the model rather than the whole article — the
    frontend renders the content from the database / SSE payload. Dumping a 1500-char
    article into the model's context would waste tokens and the model would then
    paraphrase it back.
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.database.session import async_session
from app.services.promotion_service import (
    KIND_ACTIVITY,
    KIND_RECOMMENDATION,
    KIND_REVIEW,
    KINDS,
    run_generate,
    save_promotion,
)
from app.utils.context import current_user_id


logger = logging.getLogger(__name__)

_KIND_LABELS = {
    KIND_REVIEW: "书评",
    KIND_RECOMMENDATION: "荐书文案",
    KIND_ACTIVITY: "读书会策划案",
}


@tool
async def generate_reading_promotion(book_title: str, kind: str = KIND_REVIEW) -> str:
    """生成阅读推广内容：书评（review）、荐书文案（recommendation）或读书会策划案（activity）。

    生成内容基于真实馆藏数据（作者、出版社、分类、借阅热度），不会编造书目信息。

    Args:
        book_title: 书名，可以是部分书名（如「三体」）。
        kind: 产出类型，取值 review / recommendation / activity，默认 review。
    """
    kind = (kind or KIND_REVIEW).strip().lower()
    if kind not in KINDS:
        return f"不支持的产出类型 {kind!r}，请使用 {', '.join(KINDS)} 之一。"

    uid = current_user_id.get()
    if uid is None:
        return "阅读推广内容生成需要登录后使用（游客模式下不保存生成结果）。"

    try:
        async with async_session() as session:
            result = await run_generate(session, book_title=book_title, kind=kind)
            row = await save_promotion(session, result, user_id=uid)
    except Exception as exc:
        logger.exception("reading promotion generation failed")
        return f"生成{_KIND_LABELS.get(kind, '内容')}失败：{exc}。请稍后重试。"

    label = _KIND_LABELS.get(kind, kind)
    return (
        f"已生成《{result.book_title}》的{label}（编号 {row.id}）。\n"
        f"标题：{result.title}\n\n"
        "完整内容已推送到界面展示，请用一两句话向读者说明你写了什么、适合谁读，"
        "不要在这里重复全文。"
    )


generate_reading_promotion_tool = generate_reading_promotion

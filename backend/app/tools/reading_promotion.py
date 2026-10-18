"""阅读推广智能体工具（Tier 1.1）。

A tool wrapper around :mod:`app.services.promotion_service`, so the chat agent can
generate 书评 / 荐书文案 / 读书会策划 on request.

Design notes:
  * It opens its **own** DB session (``async_session``) rather than taking one from the
    request. Tools run inside the agent's task graph, which is not guaranteed to share
    the router's session, and reaching for a request-scoped session from here caused
    cross-task surprises in the memory tools historically.
  * The result is persisted, but there is no promotion-history endpoint/page. The tool
    therefore returns the generated **content** to the model: otherwise the user only
    sees a short confirmation and the article is never displayed. The prompt tells the
    model to present the returned text in full.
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


def format_promotion_result(result, row_id: int) -> str:
    """把生成结果整理成工具返回文本；正文必须交给模型呈现给用户。

    界面没有阅读推广历史列表，所以只返回一句“已生成”会让用户永远看不到正文。
    """
    label = _KIND_LABELS.get(result.kind, result.kind)
    return (
        f"已生成《{result.book_title}》的{label}（编号 {row_id}）。\n"
        f"标题：{result.title}\n\n"
        f"{result.content}\n\n"
        "完整正文已保存在系统中；请把上面的正文完整呈现给用户，不要只给一句概述。"
    )


@tool
async def generate_reading_promotion(book_title: str, kind: str = KIND_REVIEW) -> str:
    """用途：基于馆藏信息生成书评、荐书文案或读书会策划案。
    适用场景：用户明确要求创作阅读推广内容时调用。
    参数：book_title 为书名或部分书名；kind 为 review（书评）、recommendation（荐书文案）或 activity（活动策划），默认 review。
    使用限制：仅使用真实馆藏书目信息；需要登录后生成并保存。完整正文在返回内容中，请完整呈现给用户。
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

    return format_promotion_result(result, row.id)


generate_reading_promotion_tool = generate_reading_promotion

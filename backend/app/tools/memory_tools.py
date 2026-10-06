"""Long-term memory tools.

These tools previously returned success strings without writing anything — the
actual persistence happened through a hardcoded name list in ``routers/chat.py``
that intercepted tool calls. Any other caller (or a different executor) silently
lost the data. They now write through to the database themselves.

``get_my_preferences`` was removed: ``AgentService._build_user_context`` already
injects the same reader profile automatically, and the system prompt explicitly
told the model not to call it.
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.utils.context import current_user_id


logger = logging.getLogger(__name__)


@tool
async def remember_user_preference(tag: str, detail: str = "") -> str:
    """
    用途：将用户明确表达的稳定阅读偏好保存到长期记忆。
    适用场景：用户明确表示希望今后持续按某类主题、作者、体裁或阅读风格推荐时调用。
    参数：tag 为简短偏好标签；detail 为可选的本轮补充说明，不会作为独立记忆保存。
    使用限制：不要记录临时请求、敏感信息或模型自行推断的偏好；游客模式不持久化。
    """
    user_id = current_user_id.get()
    if not user_id:
        return "无法记录偏好：当前为游客模式，登录后才会持久化记忆"

    from app.services.memory_store import upsert_preference_tag

    try:
        await upsert_preference_tag(user_id, tag, source="chat")
    except Exception:
        logger.exception("Failed to persist preference tag %r for user %s", tag, user_id)
        return f"记录偏好失败：[{tag}]，请稍后重试"

    suffix = f"（{detail}）" if detail else ""
    return f"已记录偏好: [{tag}]{suffix}"


@tool
async def log_recommendation_feedback(book_title: str, interested: bool = True) -> str:
    """
    用途：记录用户对荐书结果中具体图书的正面或负面反馈。
    适用场景：用户明确评价本轮推荐清单中的某一本书时调用。
    参数：book_title 为推荐清单中的原始书名；interested 为是否感兴趣，正面为 true，负面为 false。
    使用限制：仅记录用户明确表达的态度，不要推测；游客模式不持久化。
    """
    user_id = current_user_id.get()
    if not user_id:
        return "无法记录反馈：当前为游客模式，登录后才会持久化记忆"

    if not (book_title or "").strip():
        return "无法记录反馈：缺少图书标题"

    from app.database.session import async_session
    from app.services.recommendation_feedback_service import (
        record_recommendation_feedback,
    )

    try:
        async with async_session() as session:
            matched = await record_recommendation_feedback(session, user_id, book_title, interested)
    except Exception:
        logger.exception("Failed to persist recommendation feedback for user %s", user_id)
        return f"记录反馈失败：对《{book_title}》"

    status = "感兴趣" if interested else "不感兴趣"
    if matched:
        return f"已记录反馈: 对《{book_title}》{status}"

    # No matching RecommendationRecord (feedback can arrive long after the
    # recommendation) — a standalone record was written, so it is still persisted.
    return f"已记录反馈: 对《{book_title}》{status}（未匹配到历史推荐记录，已单独存档）"


remember_user_preference_tool = remember_user_preference
log_recommendation_feedback_tool = log_recommendation_feedback

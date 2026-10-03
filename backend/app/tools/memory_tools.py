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
    持久化记录用户偏好到长期记忆数据库。
    当用户在对话中明确表露出对某类图书、某位特定作者、某种指定主题或特定阅读风格的爱好倾向时调用，以便在未来自动生成推荐参考。

    参数：
        tag: 核心偏好的标签词。尽量简短例如“科幻”、“Python编程”、“刘慈欣”、“悬疑推理”等。
        detail: 非必要。补充说明详情，例如“用户表示想深入学习机器学习的推荐系统方向”。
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
    记录用户对本次你向他推荐的书籍结果的反馈，用于修正他的画像和优化后续推荐。
    当用户对于推荐清单里的书明确表示出“喜欢”、“想要借阅”、“写得不错”或者“毫无感觉”、“不是我想要的”等评价时调用。

    参数：
        book_title: 被评价的具体图书标题字符串。
        interested: bool 布尔值。用户如果是正面态度为 True 感兴趣，负面态度为 False 不感兴趣。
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

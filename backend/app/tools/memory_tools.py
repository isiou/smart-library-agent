"""长期记忆工具。

记忆工具自己落库：没有任何调用方按工具名拦截再代写，因此换一条调用路径也不会
静默丢数据。

这里没有读取偏好的工具 —— `AgentService._build_user_context` 已经把同一份读者画像
自动注入每轮对话，模型再调一次只是多一轮检索。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.tools.arguments import clean_text
from app.utils.context import current_user_id


logger = logging.getLogger(__name__)


@tool
async def remember_user_preference(tag: str, detail: str = "") -> str:
    """
    工具作用：把读者明确表达的稳定阅读偏好写入长期记忆。
    使用条件：读者表示今后持续按某个主题、作者、体裁或风格推荐时调用。临时请求、敏感信息和模型自行推断的偏好不要写入。
    参数与可选：`tag` 为必填的简短偏好标签；`detail` 为可选补充说明，只用于本次回复，不单独存为记忆。
    返回值：返回保存结果；游客模式下不持久化，并明确说明原因。
    失败与边界：只记录读者明确表达且适合长期保存的偏好；写入失败时说明失败原因，不声称已经保存。
    """
    user_id = current_user_id.get()
    if not user_id:
        return "无法记录偏好：当前为游客模式，登录后才会持久化记忆。"

    tag = clean_text(tag, max_chars=40)
    detail = clean_text(detail)
    if not tag:
        return "参数错误：请提供偏好标签。"

    from app.services.memory_store import upsert_preference_tag

    try:
        await upsert_preference_tag(user_id, tag, source="chat")
    except Exception:
        logger.exception("Failed to persist preference tag %r for user %s", tag, user_id)
        return f"记录偏好失败：{tag}，请稍后重试。"

    suffix = f"（{detail}）" if detail else ""
    return f"已记录偏好：{tag}{suffix}"


@tool
async def log_recommendation_feedback(book_title: str, interested: bool = True) -> str:
    """
    工具作用：记录读者对荐书结果中具体图书的正面或负面反馈。
    使用条件：读者明确评价本轮推荐清单中的某一本书时调用。读者只是继续追问详情，或不在荐书场景时，不要调用。
    参数与可选：`book_title` 为必填书名，必须与推荐清单中的书名一致；`interested` 为可选布尔值，`true` 表示感兴趣，`false` 表示不感兴趣，默认 `true`。
    返回值：返回记录结果；游客模式下不持久化，并明确说明原因。
    失败与边界：只记录读者明确表达的态度，不推测；没有匹配到历史推荐记录时仍可单独存档。
    """
    user_id = current_user_id.get()
    if not user_id:
        return "无法记录反馈：当前为游客模式，登录后才会持久化记忆。"

    book_title = clean_text(book_title, max_chars=120)
    if not book_title:
        return "参数错误：缺少图书标题。"

    from app.database.session import async_session
    from app.services.recommendation_feedback_service import (
        record_recommendation_feedback,
    )

    try:
        async with async_session() as session:
            matched = await record_recommendation_feedback(session, user_id, book_title, interested)
    except Exception:
        logger.exception("Failed to persist recommendation feedback for user %s", user_id)
        return f"记录反馈失败：对《{book_title}》的反馈未能保存，请稍后重试。"

    status = "感兴趣" if interested else "不感兴趣"
    if matched:
        return f"已记录反馈：对《{book_title}》{status}。"

    # 没有匹配到 `RecommendationRecord`（反馈可能在推荐之后很久才到来）：
    # 这条已经单独落库，所以反馈照样被记录。
    return f"已记录反馈：对《{book_title}》{status}（未匹配到历史推荐记录，已单独存档）。"


remember_user_preference_tool = remember_user_preference
log_recommendation_feedback_tool = log_recommendation_feedback

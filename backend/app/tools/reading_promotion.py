"""阅读推广智能体工具（Tier 1.1）。

`app.services.promotion_service` 的工具包装，让对话智能体按需生成书评、荐书文案与
读书会策划。

两条约束：

1) 工具自己开 `async_session`，不取请求作用域的会话。工具跑在智能体的任务图里，
   不保证与某个路由的会话同处一个任务，跨任务共用会话会带来状态意外。
2) 生成结果会落库，但没有推广历史端点或页面，所以工具必须把正文返回给模型；
   只回一句确认的话，用户永远看不到这篇文章。提示词要求模型完整呈现返回正文。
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
from app.tools.arguments import clean_text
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
    """
    工具作用：基于真实馆藏信息生成书评、荐书文案或读书会策划案。
    使用条件：读者明确要求创作阅读推广内容时调用。只查询书目或推荐列表时改用 `search_books` 或 `recommend_books`。
    参数与可选：`book_title` 为必填书名或部分书名；`kind` 可取 `review`、`recommendation` 或 `activity`，默认 `review`。
    返回值：返回完整正文（Markdown），模型必须把正文完整呈现给读者，不要只给概述。
    失败与边界：需要登录后生成并保存；只使用真实馆藏信息，缺失处不编造；生成失败时说明失败类型，不输出半成品。
    """
    kind = clean_text(kind).lower() or KIND_REVIEW
    if kind not in KINDS:
        return f"不支持的产出类型 {kind!r}，请使用 {', '.join(KINDS)} 之一。"

    book_title = clean_text(book_title, max_chars=120)
    if not book_title:
        return "参数错误：请提供书名。"

    uid = current_user_id.get()
    if uid is None:
        return "阅读推广内容生成需要登录后使用（游客模式下不保存生成结果）。"

    try:
        async with async_session() as session:
            result = await run_generate(session, book_title=book_title, kind=kind)
            row = await save_promotion(session, result, user_id=uid)
    except Exception:
        logger.exception("reading promotion generation failed")
        return f"生成{_KIND_LABELS.get(kind, '内容')}失败，请稍后重试。"

    return format_promotion_result(result, row.id)


generate_reading_promotion_tool = generate_reading_promotion

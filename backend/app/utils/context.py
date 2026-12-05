"""请求级 ContextVar 上下文及收集器重导出"""

from __future__ import annotations

import contextvars

from app.utils.collectors import (
    CardCollector,
    SourcesCollector,
    current_cards,
    current_sources,
    get_cards_collector,
    get_sources_collector,
)


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)

# 当前请求主体角色
current_user_role: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_user_role", default=None
)

# 请求链路关联标识
request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """获取当前请求的关联标识

    Returns:
        处理结果
    """
    return request_id.get()


# 本轮对话联网权限标记
web_search_allowed: contextvars.ContextVar[bool | None] = contextvars.ContextVar(
    "web_search_allowed", default=None
)


def web_search_blocked() -> bool:
    """判断本轮对话是否显式禁止联网检索

    Returns:
        布尔结果
    """
    return web_search_allowed.get() is False


# 本轮用户原始提问文本
current_question: contextvars.ContextVar[str] = contextvars.ContextVar("current_question", default="")


__all__ = [
    "CardCollector",
    "SourcesCollector",
    "current_cards",
    "current_question",
    "current_sources",
    "current_user_id",
    "current_user_role",
    "get_cards_collector",
    "get_request_id",
    "get_sources_collector",
    "request_id",
    "web_search_allowed",
    "web_search_blocked",
]

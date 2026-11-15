"""请求级上下文，随 ContextVar 传入 Agent 工具的执行过程。

收集器实现放在 `app.utils.collectors`，这里 re-export 保持旧导入路径可用。
"""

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

# 当前请求角色：None 表示不在对话请求内；管理员工具只在角色显式非 admin 时拒绝。
current_user_role: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_user_role", default=None
)

# 请求关联编号：由中间件生成或透传，审计日志与错误编号共用。
request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """返回当前请求的关联编号；不在请求上下文时返回 None。"""
    return request_id.get()


# 本轮是否授权联网：None 表示不在对话请求内，False 是显式关闭，工具必须拒绝外发查询。
web_search_allowed: contextvars.ContextVar[bool | None] = contextvars.ContextVar(
    "web_search_allowed", default=None
)


def web_search_blocked() -> bool:
    """本轮对话明确关闭联网时返回 True。"""
    return web_search_allowed.get() is False


# 本轮用户原始问题：搜索工具把它作为 ori_question 传给搜索服务，帮助理解检索意图。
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

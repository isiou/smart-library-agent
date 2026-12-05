"""安全审计日志记录"""

from __future__ import annotations

import logging

from app.utils.context import get_request_id
from app.utils.rate_limit import client_ip


logger = logging.getLogger("app.audit")


def _one_line(value: object) -> str:
    """将字段值压缩为单行文本以防止日志注入"""
    return str(value).replace("\r", " ").replace("\n", " ")


def audit(
    action: str,
    *,
    actor_id: int | None = None,
    target: str | int | None = None,
    result: str = "ok",
    request=None,
    detail: str | None = None,
) -> None:
    """
    输出结构化安全审计日志

    Args:
        action: 操作动作标识
        actor_id: 操作者用户 ID
        target: 目标资源标识
        result: 操作结果状态
        request: 请求对象（用于提取客户端 IP）
        detail: 附加说明（禁止包含敏感信息）
    """
    ip = client_ip(request) if request is not None else "-"
    logger.info(
        "审计 action=%s actor_id=%s target=%s result=%s ip=%s request_id=%s detail=%s",
        _one_line(action),
        actor_id if actor_id is not None else "-",
        _one_line(target) if target is not None else "-",
        _one_line(result),
        _one_line(ip),
        get_request_id() or "-",
        _one_line(detail) if detail else "-",
    )

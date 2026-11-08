"""安全审计日志：记录谁在何时对谁做了什么。

只写结构化文件日志，不建审计表。调用方不得传入密码、令牌、消息正文或
查询串；这些内容不属于审计字段。
"""

from __future__ import annotations

import logging

from app.utils.context import get_request_id
from app.utils.rate_limit import client_ip


logger = logging.getLogger("app.audit")


def _one_line(value: object) -> str:
    """把字段压成单行：审计行按 `key=value` 解析，字段内的换行可伪造新记录。"""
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
    """记录一条审计事件。"""
    ip = client_ip(request) if request is not None else "-"
    logger.info(
        "audit action=%s actor_id=%s target=%s result=%s ip=%s request_id=%s detail=%s",
        _one_line(action),
        actor_id if actor_id is not None else "-",
        _one_line(target) if target is not None else "-",
        _one_line(result),
        _one_line(ip),
        get_request_id() or "-",
        _one_line(detail) if detail else "-",
    )

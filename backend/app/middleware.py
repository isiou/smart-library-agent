"""请求级 ASGI 中间件"""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders

from app.utils.context import request_id


# 独立请求日志记录器
logger = logging.getLogger("app.request")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIDMiddleware:
    """透传或生成 X-Request-ID 并记录请求耗时日志"""

    def __init__(self, app) -> None:
        """初始化信息"""
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        """call信息

        Args:
            scope: 参数值
            receive: 参数值
            send: 参数值
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers") or [])
        raw = incoming.get(b"x-request-id", b"")
        candidate = raw.decode("latin-1", "ignore").strip()
        value = candidate if _REQUEST_ID_RE.fullmatch(candidate) else uuid.uuid4().hex[:12]

        token = request_id.set(value)

        started = time.perf_counter()
        recorded = False

        def _record(status, exc: BaseException | None = None) -> None:
            """确保单次请求只输出一条访问日志"""
            nonlocal recorded
            if recorded:
                return
            recorded = True
            elapsed_ms = (time.perf_counter() - started) * 1000
            if exc is None:
                logger.info(
                    "%s %s %s %.1fms",
                    scope.get("method", "-"),
                    scope.get("path", "-"),
                    status,
                    elapsed_ms,
                )
            else:
                logger.error(
                    "%s %s %s %.1fms",
                    scope.get("method", "-"),
                    scope.get("path", "-"),
                    status,
                    elapsed_ms,
                    exc_info=exc,
                )

        async def send_with_header(message):
            """send请求头信息

            Args:
                message: 消息参数
            """
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = value
                # 流式响应在发出响应头时记录初始耗时
                _record(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        except Exception as exc:
            # 记录未捕获异常对应的 500 状态与堆栈
            _record(500, exc)
            raise
        finally:
            # 无响应头且无异常路径的兜底记录
            _record(0)
            request_id.reset(token)

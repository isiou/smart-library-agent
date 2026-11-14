"""请求级中间件。"""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders

from app.utils.context import request_id


# 单独一层，避免与应用业务日志混在一起按模块过滤。
logger = logging.getLogger("app.request")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIDMiddleware:
    """透传或生成 X-Request-ID 并记录每请求一条耗时日志；用纯 ASGI 实现以免干扰流式响应的取消传播。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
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
            """同一次请求只记一条，避免正常路径与异常路径重复。"""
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
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = value
                # 流式响应在这里记的是响应头就绪的耗时，后续分片由业务侧日志覆盖。
                _record(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        except Exception as exc:
            # 未被处理的异常：status 记 500，堆栈只在这里记一次。
            _record(500, exc)
            raise
        finally:
            # 兜底：应用既没发响应也没抛异常（正常不会发生）。0 表示未发出响应头。
            _record(0)
            request_id.reset(token)

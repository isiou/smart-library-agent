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
    """透传或生成 X-Request-ID，并写入请求上下文与响应头。

    使用纯 ASGI 中间件而不是 BaseHTTPMiddleware：对话端点是流式响应，
    后者会包一层任务，增加断开时取消传播的复杂度。

    同时承担「每次请求一条耗时日志」的职责：uvicorn 的 access log 参数里
    没有耗时字段（只有 client/method/path/version/status），线上「接口变慢」
    没有任何出口。只记 `scope["path"]`，不记 query string —— 与
    `logging_utils.StripQueryFilter` 同一口径：检索词等查询内容不落盘。
    """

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
                # 流式响应（对话 SSE）在这里就落了日志，记到的是「响应头就绪」的
                # 耗时；后续分片的耗时由业务侧日志覆盖。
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

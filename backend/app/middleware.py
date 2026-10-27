"""请求级中间件。"""

from __future__ import annotations

import re
import uuid

from starlette.datastructures import MutableHeaders

from app.utils.context import request_id


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIDMiddleware:
    """透传或生成 X-Request-ID，并写入请求上下文与响应头。

    使用纯 ASGI 中间件而不是 BaseHTTPMiddleware：对话端点是流式响应，
    后者会包一层任务，增加断开时取消传播的复杂度。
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

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = value
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            request_id.reset(token)

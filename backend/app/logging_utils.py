"""日志过滤器：access log 不记录查询串，应用日志带 request_id。"""

from __future__ import annotations

import logging

from app.utils.context import get_request_id


class RequestIDFilter(logging.Filter):
    """把当前请求的 request_id 写进 LogRecord，供 formatter 关联同一次请求。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id() or "-"
        return True


class StripQueryFilter(logging.Filter):
    """把 uvicorn access log 里的 path?query 截断为 path。

    uvicorn 的 access 参数是
    `(client_addr, method, full_path, http_version, status_code)`；
    页面与 API 的 path 仍保留，检索词等查询内容不再落盘。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            full_path = str(args[2])
            if "?" in full_path:
                record.args = (args[0], args[1], full_path.split("?", 1)[0], *args[3:])
        return True

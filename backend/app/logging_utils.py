"""日志过滤器（剥离查询串与注入 request_id）"""

from __future__ import annotations

import logging

from app.utils.context import get_request_id


class RequestIDFilter(logging.Filter):
    """向日志记录注入当前请求的 request_id"""

    def filter(self, record: logging.LogRecord) -> bool:
        """注入 request_id 属性并放行日志

        Args:
            record: 记录参数

        Returns:
            布尔结果
        """
        record.request_id = get_request_id() or "-"
        return True


class StripQueryFilter(logging.Filter):
    """截断访问日志路径中的 URL 查询字符串"""

    def filter(self, record: logging.LogRecord) -> bool:
        """清理访问日志路径参数中的查询串并放行日志

        Args:
            record: 记录参数

        Returns:
            布尔结果
        """
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            full_path = str(args[2])
            if "?" in full_path:
                record.args = (args[0], args[1], full_path.split("?", 1)[0], *args[3:])
        return True

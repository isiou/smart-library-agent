"""轻量级嵌入模型运行时状态存储"""

from __future__ import annotations

import threading


_lock = threading.Lock()
_embedding_ready = False
_embedding_error: str | None = None


def set_embedding_status(ready: bool, error: Exception | None = None) -> None:
    """更新嵌入模型最近一次探测或调用状态

    Args:
        ready: 模型是否可用
        error: 最近发生的异常实例
    """
    global _embedding_ready, _embedding_error
    with _lock:
        _embedding_ready = ready
        _embedding_error = str(error)[:200] if error is not None else None


def embedding_status() -> tuple[bool, str | None]:
    """返回嵌入模型状态与最近错误摘要

    Returns:
        处理结果
    """
    with _lock:
        return _embedding_ready, _embedding_error

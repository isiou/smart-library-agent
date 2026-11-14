"""轻量运行时状态：供健康检查读取，避免为了探活导入重量级依赖。"""

from __future__ import annotations

import threading


_lock = threading.Lock()
_embedding_ready = False
_embedding_error: str | None = None


def set_embedding_status(ready: bool, error: Exception | None = None) -> None:
    """更新嵌入模型最近一次调用状态。

    Args:
        ready: 是否就绪。
        error: 最近一次错误，None 表示无错误。
    """
    global _embedding_ready, _embedding_error
    with _lock:
        _embedding_ready = ready
        _embedding_error = str(error)[:200] if error is not None else None


def embedding_status() -> tuple[bool, str | None]:
    """返回 (是否就绪, 最近错误摘要)。"""
    with _lock:
        return _embedding_ready, _embedding_error

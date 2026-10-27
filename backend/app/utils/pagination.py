"""分页参数的唯一换算入口。"""

from __future__ import annotations


def page_window(page: int, size: int) -> tuple[int, int]:
    """返回 SQL 用的 (offset, limit)；页码从 1 开始。"""
    return max(0, (page - 1) * size), size

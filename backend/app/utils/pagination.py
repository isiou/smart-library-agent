"""分页参数的唯一换算入口。"""

from __future__ import annotations


def page_window(page: int, size: int) -> tuple[int, int]:
    """把页码换算成 SQL 用的 (offset, limit)。

    Args:
        page: 页码，从 1 开始。
        size: 每页条数。
    """
    return max(0, (page - 1) * size), size

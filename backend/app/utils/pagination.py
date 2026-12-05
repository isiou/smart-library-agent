"""统一分页偏移量计算"""

from __future__ import annotations


def page_window(page: int, size: int) -> tuple[int, int]:
    """将页码与页大小换算为 SQL (offset, limit)

    Args:
        page: 页码（从 1 开始）
        size: 每页记录数

    Returns:
        处理结果
    """
    return max(0, (page - 1) * size), size

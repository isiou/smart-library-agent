"""DeepSeek 消息内容块读取工具"""

from __future__ import annotations

from typing import Any


def content_blocks(message: Any) -> list[dict]:
    """取出消息的内容块列表

    Args:
        message: 模型消息或含 content 的字典

    Returns:
        处理结果
    """
    content = getattr(message, "content", None)
    if isinstance(content, dict):  # 兼容直接传响应体字典
        return [content]
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []

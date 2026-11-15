"""DeepSeek 消息内容块的读取工具。"""

from __future__ import annotations

from typing import Any


def content_blocks(message: Any) -> list[dict]:
    """取出消息的内容块列表；纯文本消息返回空列表。

    Args:
        message: `AIMessage`、流式聚合块或含 `content` 的 dict。
    """
    content = getattr(message, "content", None)
    if isinstance(content, dict):  # 兼容直接传响应体 dict
        return [content]
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []

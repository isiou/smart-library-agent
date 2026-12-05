"""内容安全审核拒答识别与回答替换"""

from __future__ import annotations

from typing import Any

from app.config import DEEPSEEK_SAFETY_CHECK
from app.services.deepseek.blocks import content_blocks


# 命中内容安全审核时替换已展示回答的文案
REFUSAL_ANSWER = (
    "抱歉，这个问题涉及的内容不在我可以回答的范围内。你可以换个问法，或者让我帮你检索馆藏、规章与阅读活动。"
)


def safety_check_requires_thinking() -> bool:
    """判断内容安全审核是否强制启用思考

    Returns:
        布尔结果
    """
    return DEEPSEEK_SAFETY_CHECK == "high"


def extract_refusal(message: Any) -> str | None:
    """读取模型输出中的拒答标记

    Args:
        message: 模型输出消息

    Returns:
        处理结果
    """
    for block in content_blocks(message):
        if block.get("type") != "refusal":
            continue
        text = block.get("refusal") or block.get("text") or ""
        return text if isinstance(text, str) else ""
    return None

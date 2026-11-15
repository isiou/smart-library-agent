"""内容安全审核：识别拒答并按文档替换已展示的回答。

文档规定：命中 `safety_check` 时响应以拒答结束，已流式下发的文本无法撤回，
调用方必须删除已展示的回答并换成自己的拒答文案。
"""

from __future__ import annotations

from typing import Any

from app.config import DEEPSEEK_SAFETY_CHECK
from app.services.deepseek.blocks import content_blocks


#: 命中内容安全审核时替换已展示回答的文案。
REFUSAL_ANSWER = (
    "抱歉，这个问题涉及的内容不在我可以回答的范围内。你可以换个问法，或者让我帮你检索馆藏、规章与阅读活动。"
)


def safety_check_requires_thinking() -> bool:
    """内容安全审核是否要求思考模式。

    服务端约束（文档未写明，实测 400）：请求带客户端 function 工具时，
    `safety_check` 只能与思考模式同时使用。`low` 等同默认检查，不单独发送。
    """
    return DEEPSEEK_SAFETY_CHECK == "high"


def extract_refusal(message: Any) -> str | None:
    """读取拒答标记；未命中内容安全审核时返回 None。

    Responses API 把拒答放在 `output` 的 `message.refusal` 内容块里，
    LangChain 映射为 `{"type": "refusal", "refusal": ...}`。

    Args:
        message: 一次模型调用的输出消息。
    """
    for block in content_blocks(message):
        if block.get("type") != "refusal":
            continue
        text = block.get("refusal") or block.get("text") or ""
        return text if isinstance(text, str) else ""
    return None

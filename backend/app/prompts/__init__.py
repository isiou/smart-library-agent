"""提示词：对话系统提示词、工具速查与文档整理/解析提示词。"""

from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.document_prompt import (
    ACTIVITY_REFINE_PROMPT,
    JSON_ENTRIES_PROMPT,
    REFINE_PROMPTS,
)


__all__ = [
    "ACTIVITY_REFINE_PROMPT",
    "CHAT_SYSTEM_PROMPT",
    "JSON_ENTRIES_PROMPT",
    "REFINE_PROMPTS",
    "TOOL_GUIDANCE",
]

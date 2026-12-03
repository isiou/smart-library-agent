"""提示词常量与人格块的统一导出入口"""

from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.context_blocks import USER_QUESTION_MARKER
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
    "USER_QUESTION_MARKER",
]

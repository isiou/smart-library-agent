from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.document_prompt import (
    DEEPSEEK_JSON_PROMPT,  # backward compat
    JSON_ENTRIES_PROMPT,
    REFINE_PROMPT,  # backward compat
    REFINE_PROMPTS,
)

__all__ = [
    "CHAT_SYSTEM_PROMPT",
    "DEEPSEEK_JSON_PROMPT",
    "JSON_ENTRIES_PROMPT",
    "REFINE_PROMPT",
    "REFINE_PROMPTS",
    "TOOL_GUIDANCE",
]

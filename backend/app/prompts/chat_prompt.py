"""对话系统提示词与跨工具路由表，字面标记须与 `context_blocks` 同步"""

from app.prompts.loader import load_prompt


CHAT_SYSTEM_PROMPT = load_prompt("chat", "system.md")
TOOL_GUIDANCE = load_prompt("chat", "tool_guidance.md")

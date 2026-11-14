"""对话 Agent 的系统提示词与跨工具路由表，正文在同目录 .md 文件中，字面标记须与 `context_blocks.py` 同步。"""

from app.prompts.loader import load_prompt


CHAT_SYSTEM_PROMPT = load_prompt("chat", "system.md")
TOOL_GUIDANCE = load_prompt("chat", "tool_guidance.md")

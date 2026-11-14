"""会话标题生成。"""

from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.prompts.title_prompt import build_title_system_prompt
from app.services.llm_factory import LLMService


logger = logging.getLogger(__name__)

# 标题字数上限（按字符计，中文标题 12–16 字在侧栏里刚好一行放得下）。
TITLE_MAX_CHARS = 16

# 等待标题任务落地的上限（秒），超时退回 `fallback_title()`。
TITLE_WAIT_SECONDS = 1.5

# 传给模型的用户文本上限：标题只需要开场白，不需要整段长文。
_SOURCE_MAX_CHARS = 500

# 需要剥掉的前缀：模型有时会把提示词里的字段名一起写出来。
_PREFIX_RE = re.compile(r"^\s*(?:标题|会话标题|title)\s*[:：]\s*", re.IGNORECASE)
# 需要剥掉的包裹字符（成对时剥一次）。
_WRAPPERS = (
    ("《", "》"),
    ("「", "」"),
    ("『", "』"),
    ('"', '"'),
    ("'", "'"),
    ("`", "`"),
)
# 结尾的标点：标题不需要。
_TRAILING_PUNCT = "。．.，,；;：:！!？?、~～ \t"
# 两端剥离结尾标点与包裹字符，兼容不成对的退化输出。
_TRIM_CHARS = _TRAILING_PUNCT + "《》「」『』\"'`"


def clean_title(raw: str) -> str:
    """清理模型输出并截断成标题，无可用内容时返回空串。

    Args:
        raw: 模型原始输出。
    """
    text = (raw or "").replace("\r", " ").replace("\n", " ").strip()
    text = _PREFIX_RE.sub("", text)
    # 只剥一层：模型偶尔会写《「标题」》。
    for left, right in _WRAPPERS:
        if text.startswith(left) and text.endswith(right) and len(text) > len(left) + len(right):
            text = text[len(left) : -len(right)].strip()
            break
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(_TRIM_CHARS)
    return text[:TITLE_MAX_CHARS].strip()


def fallback_title(first_message: str) -> str:
    """模型不可用时的退路：取首句前 50 个字符。"""
    return re.sub(r"\s+", " ", (first_message or "").strip())[:50]


def _extract_text(message: object) -> str:
    """从 `AIMessage` 里取纯文本，丢弃思考等非文本块。"""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return ""


async def generate_session_title(first_message: str) -> str:
    """调用对话模型生成会话标题；任何失败都返回空串，由调用方退回 `fallback_title`。"""
    source = re.sub(r"\s+", " ", (first_message or "").strip())[:_SOURCE_MAX_CHARS]
    if not source:
        return ""

    try:
        response = await LLMService.get_instance().llm.ainvoke(
            [
                SystemMessage(content=build_title_system_prompt(TITLE_MAX_CHARS)),
                HumanMessage(content=source),
            ]
        )
    except Exception:
        logger.warning("会话标题生成失败，改用首句截断", exc_info=True)
        return ""

    return clean_title(_extract_text(response))


__all__ = [
    "TITLE_MAX_CHARS",
    "TITLE_WAIT_SECONDS",
    "clean_title",
    "fallback_title",
    "generate_session_title",
]

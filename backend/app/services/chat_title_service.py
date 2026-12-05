"""会话标题生成"""

from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.prompts.title_prompt import build_title_system_prompt
from app.services.llm_factory import LLMService


logger = logging.getLogger(__name__)

# 标题字符数上限
TITLE_MAX_CHARS = 16

# 等待标题任务落地的超时秒数
TITLE_WAIT_SECONDS = 1.5

# 传给模型的用户文本字符上限
_SOURCE_MAX_CHARS = 500

# 需要从标题中剥离的字段名前缀
_PREFIX_RE = re.compile(r"^\s*(?:标题|会话标题|title)\s*[:：]\s*", re.IGNORECASE)
# 需要从标题中剥离的成对包裹字符
_WRAPPERS = (
    ("《", "》"),
    ("「", "」"),
    ("『", "』"),
    ('"', '"'),
    ("'", "'"),
    ("`", "`"),
)
# 需要从标题中剥离的结尾标点
_TRAILING_PUNCT = "。．.，,；;：:！!？?、~～ \t"
# 剥离两端标点与包裹字符
_TRIM_CHARS = _TRAILING_PUNCT + "《》「」『』\"'`"


def clean_title(raw: str) -> str:
    """清理模型输出并截断为标题

    Args:
        raw: 模型原始输出

    Returns:
        文本结果
    """
    text = (raw or "").replace("\r", " ").replace("\n", " ").strip()
    text = _PREFIX_RE.sub("", text)
    # 仅剥离一层包裹字符
    for left, right in _WRAPPERS:
        if text.startswith(left) and text.endswith(right) and len(text) > len(left) + len(right):
            text = text[len(left) : -len(right)].strip()
            break
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(_TRIM_CHARS)
    return text[:TITLE_MAX_CHARS].strip()


def fallback_title(first_message: str) -> str:
    """从首句截取回退标题

    Args:
        first_message: 文本结果

    Returns:
        文本结果
    """
    return re.sub(r"\s+", " ", (first_message or "").strip())[:50]


def _extract_text(message: object) -> str:
    """从模型消息中提取纯文本"""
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
    """调用模型生成会话标题

    Args:
        first_message: 文本结果

    Returns:
        文本结果
    """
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

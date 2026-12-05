"""LLM 响应 JSON 提取与解析工具"""

from __future__ import annotations

import json
import re


# 匹配大小写不敏感的 Markdown 代码围栏
FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def _strip_fence(text: str) -> str:
    """剥离 Markdown 代码围栏并返回内部文本"""
    match = FENCE_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return text.strip()


def _try_loads(text: str) -> object | None:
    """尝试反序列化 JSON，格式错误时返回 None"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _span(text: str, open_char: str, close_char: str) -> str | None:
    """截取首尾定界符之间的子串"""
    start = text.find(open_char)
    end = text.rfind(close_char)
    if start == -1 or end <= start:
        return None
    return text[start : end + 1]


def _extract_json(text: str, expected_type: type, open_char: str, close_char: str, label: str):
    """提取指定 JSON 容器类型，整体解析失败时退回首尾括号截取"""
    source = _strip_fence(text or "")
    if not source:
        raise ValueError(f"文本为空，无法提取 JSON {label}")

    parsed = _try_loads(source)
    if isinstance(parsed, expected_type):
        return parsed

    candidate = _span(source, open_char, close_char)
    if candidate is None:
        raise ValueError(f"文本里没有 JSON {label}的括号")
    parsed = _try_loads(candidate)
    if not isinstance(parsed, expected_type):
        raise ValueError(f"文本里的 {open_char}…{close_char} 片段不是合法 JSON {label}")
    return parsed


def extract_json_object(text: str) -> dict:
    """提取文本中的 JSON 对象

    Args:
        text: 模型输出原文

    Raises:
        ValueError: 未包含合法 JSON 对象

    Returns:
        字典结果
    """
    return _extract_json(text, dict, "{", "}", "对象")


def try_extract_json_object(text: str) -> dict | None:
    """提取文本中的 JSON 对象，解析失败返回 None

    Args:
        text: 模型输出原文

    Returns:
        处理结果
    """
    try:
        return extract_json_object(text or "")
    except ValueError:
        return None


def extract_json_array(text: str) -> list:
    """提取文本中的 JSON 数组

    Args:
        text: 模型输出原文

    Raises:
        ValueError: 未包含合法 JSON 数组

    Returns:
        列表结果
    """
    return _extract_json(text, list, "[", "]", "数组")

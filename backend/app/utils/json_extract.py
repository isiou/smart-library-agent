"""从 LLM 返回的文本里提取 JSON，容忍代码围栏与前后散文，失败一律抛 `ValueError`。"""

from __future__ import annotations

import json
import re


# 代码围栏：语言标签大小写不敏感（JSON 标签同样要剥），内容跨行。
FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def _strip_fence(text: str) -> str:
    """取出代码围栏内的内容；没有围栏时返回 strip 后的原文。"""
    match = FENCE_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return text.strip()


def _try_loads(text: str) -> object | None:
    """`json.loads`，失败返回 None，供判断是否退回括号截取。"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _span(text: str, open_char: str, close_char: str) -> str | None:
    """首个 open_char 到末个 close_char 之间的片段；找不到返回 None。"""
    start = text.find(open_char)
    end = text.rfind(close_char)
    if start == -1 or end <= start:
        return None
    return text[start : end + 1]


def extract_json_object(text: str) -> dict:
    """提取文本里的 JSON 对象，先整体解析，失败再截取首个 `{` 到末个 `}`。

    Args:
        text: 模型返回的原文。

    Raises:
        ValueError: 没有可解析的 JSON 对象。
    """
    source = _strip_fence(text or "")
    if not source:
        raise ValueError("文本为空，无法提取 JSON 对象")

    parsed = _try_loads(source)
    if isinstance(parsed, dict):
        return parsed

    candidate = _span(source, "{", "}")
    if candidate is None:
        raise ValueError("文本里没有 JSON 对象的括号")
    parsed = _try_loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("文本里的 {…} 片段不是合法 JSON 对象")
    return parsed


def try_extract_json_object(text: str) -> dict | None:
    """提取文本里的 JSON 对象，失败返回 None 而不抛异常。

    Args:
        text: 模型返回的原文。
    """
    try:
        return extract_json_object(text or "")
    except ValueError:
        return None


def extract_json_array(text: str) -> list:
    """提取文本里的 JSON 数组，整体解析成对象时退回括号截取取出其中的数组。

    Args:
        text: 模型返回的原文。

    Raises:
        ValueError: 没有可解析的 JSON 数组。
    """
    source = _strip_fence(text or "")
    if not source:
        raise ValueError("文本为空，无法提取 JSON 数组")

    parsed = _try_loads(source)
    if isinstance(parsed, list):
        return parsed

    candidate = _span(source, "[", "]")
    if candidate is None:
        raise ValueError("文本里没有 JSON 数组的括号")
    parsed = _try_loads(candidate)
    if not isinstance(parsed, list):
        raise ValueError("文本里的 […] 片段不是合法 JSON 数组")
    return parsed

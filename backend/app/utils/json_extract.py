"""从 LLM 返回的文本里提取 JSON。

模型经常把 JSON 包在代码围栏里，或在前后附带解释性散文，围栏语言标签的大小写
也不固定。这里是一份统一实现，对大小写与换行的容忍度是原先各服务里几份实现的
超集。

回归绊线：`document_service` / `analysis_service` / `special_collection_service` /
`latest_news_service` 曾各自实现「剥围栏 + 取首尾括号 + `json.loads`」，
彼此行为不一致。新增解析需求请走这里，不要再各写一套。

失败一律抛 `ValueError`（`json.JSONDecodeError` 也是它的子类），调用方沿用原有
处理：返回 `None`、返回空列表，或让本轮审核继续待审。
"""

from __future__ import annotations

import json
import re


# 代码围栏：语言标签大小写不敏感（JSON 标签同样要剥），内容跨行。
FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def _strip_fence(text: str) -> str:
    """取出代码围栏内的内容；没有围栏时返回 strip 后的原文。

    围栏未配对（例如模型只输出了开头那三个反引号加 json）时不在这里补救：
    首尾括号截取仍然有效。
    """
    match = FENCE_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return text.strip()


def _try_loads(text: str) -> object | None:
    """`json.loads`，失败返回 None，供「先整体解析、再退回括号截取」判断。"""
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
    """提取文本里的 JSON 对象。

    先按整体解析，失败再截取首个 `{` 到末个 `}`，后者才能穿透前后的散文。
    没有可解析的对象时抛 `ValueError`。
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


def extract_json_array(text: str) -> list:
    """提取文本里的 JSON 数组。

    与 `extract_json_object` 同构：先整体解析，失败再截取首个 `[` 到末个 `]`。
    整体解析成 `{"items": [...]}` 这类对象时退回括号截取，取出其中的数组——
    最新消息审核依赖这一点。没有可解析的数组时抛 `ValueError`。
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

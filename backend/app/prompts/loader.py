"""提示词 .md 文件加载器：占位符统一 `{{NAME}}` 由 `render()` 字面替换，不用 `str.format`。"""

from __future__ import annotations

from functools import cache
from pathlib import Path


PROMPTS_ROOT = Path(__file__).resolve().parent


@cache
def load_prompt(*parts: str) -> str:
    """按相对路径读取提示词 .md 文件（UTF-8），去掉首尾空行后缓存返回，文件缺失直接抛错不降级。

    Args:
        *parts: 相对 `app/prompts/` 的路径分段，如 "chat", "system.md"。
    """
    path = PROMPTS_ROOT.joinpath(*parts)
    return path.read_text(encoding="utf-8").strip("\n")


def render(template: str, **values: str) -> str:
    """把 `{{NAME}}` 占位符替换为给定值，未提供的占位符保持原样。

    Args:
        template: 含占位符的提示词模板。
        **values: 占位符名与替换值。
    """
    text = template
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text

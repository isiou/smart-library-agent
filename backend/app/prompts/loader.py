"""提示词 .md 文件加载与占位符字面替换渲染"""

from __future__ import annotations

from functools import cache
from pathlib import Path


PROMPTS_ROOT = Path(__file__).resolve().parent


@cache
def load_prompt(*parts: str) -> str:
    """读取提示词 .md 文件并缓存，文件缺失直接抛错

    Args:
        *parts: 相对 app/prompts 的路径分段
        parts: 文本结果

    Returns:
        文本结果
    """
    path = PROMPTS_ROOT.joinpath(*parts)
    return path.read_text(encoding="utf-8").strip("\n")


def render(template: str, **values: str) -> str:
    """将占位符替换为给定值，未提供的占位符保持原样

    Args:
        template: 含占位符的提示词模板
        **values: 占位符名与替换值
        values: 文本结果

    Returns:
        文本结果
    """
    text = template
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text

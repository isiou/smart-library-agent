"""特藏数字人文提示词：三元组抽取与 AI 策展，正文在同目录 `special/` 的 .md 文件中。"""

from app.prompts.loader import load_prompt, render


TRIPLE_SYSTEM_TEMPLATE = load_prompt("special", "triple_system.md")
CURATION_SYSTEM = load_prompt("special", "curation_system.md")


def build_triple_system(entity_types: tuple[str, ...] | list[str]) -> str:
    """把实体类型表填入三元组抽取提示词。

    Args:
        entity_types: 实体类型列表，用顿号连接后替换占位符。
    """
    return render(TRIPLE_SYSTEM_TEMPLATE, ENTITY_TYPES="、".join(entity_types))

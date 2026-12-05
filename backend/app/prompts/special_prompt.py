"""特藏三元组抽取与数字人文策展提示词"""

from app.prompts.loader import load_prompt, render


TRIPLE_SYSTEM_TEMPLATE = load_prompt("special", "triple_system.md")
CURATION_SYSTEM = load_prompt("special", "curation_system.md")


def build_triple_system(entity_types: tuple[str, ...] | list[str]) -> str:
    """将实体类型表填入三元组抽取提示词

    Args:
        entity_types: 实体类型列表，用顿号连接

    Returns:
        文本结果
    """
    return render(TRIPLE_SYSTEM_TEMPLATE, ENTITY_TYPES="、".join(entity_types))

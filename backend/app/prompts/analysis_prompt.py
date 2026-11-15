"""AI 解读层提示词：空间解读与个人阅读画像，只解读给定的 SQL 事实并输出固定 JSON 契约。"""

from __future__ import annotations

from app.prompts.loader import load_prompt, render


SYSTEM_PROMPT = load_prompt("analysis", "system.md")
SPACE_INSTRUCTION = load_prompt("analysis", "space.md")


def build_reader_instruction(*, display_name: str, department: str | None, grade: str | None) -> str:
    """渲染个人阅读画像的任务说明。

    Args:
        display_name: 读者显示名。
        department: 院系，None 时显示未知。
        grade: 年级，None 时显示未知。
    """
    return render(
        load_prompt("analysis", "reader.md"),
        NAME=display_name,
        DEPARTMENT=department or "未知院系",
        GRADE=grade or "未知年级",
    )

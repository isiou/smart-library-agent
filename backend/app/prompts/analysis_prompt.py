"""空间使用分析与个人阅读画像解读提示词"""

from __future__ import annotations

from app.prompts.loader import load_prompt, render


SYSTEM_PROMPT = load_prompt("analysis", "system.md")
SPACE_INSTRUCTION = load_prompt("analysis", "space.md")


def build_reader_instruction(*, display_name: str, department: str | None, grade: str | None) -> str:
    """生成个人阅读画像解读任务说明

    Args:
        display_name: 读者显示名
        department: 院系（None 时显示未知）
        grade: 年级（None 时显示未知）

    Returns:
        文本结果
    """
    return render(
        load_prompt("analysis", "reader.md"),
        NAME=display_name,
        DEPARTMENT=department or "未知院系",
        GRADE=grade or "未知年级",
    )

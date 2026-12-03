"""AI 解读响应模型"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AnalysisOut(BaseModel):
    """AI 解读结果响应"""

    scope: str
    subject_key: str = ""
    title: str = ""
    summary: str = ""
    findings: list[dict] = Field(default_factory=list)
    actions: list[dict] = Field(default_factory=list)
    cited_numbers: list[str] = Field(default_factory=list)
    provider: str = ""
    cached: bool = False
    stale: bool = False
    generated_at: str = ""
    # 数据范围边界说明
    scope_note: str = ""
    # 样本充分性标记（仅阅读画像使用）
    sufficient: bool | None = None

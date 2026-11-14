"""AI 解读层的响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AnalysisOut(BaseModel):
    """AI 解读结果响应。"""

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
    # 数据边界说明（例如画像不含到馆数据）
    scope_note: str = ""
    # 仅阅读画像使用：样本是否足以支撑结论
    sufficient: bool | None = None

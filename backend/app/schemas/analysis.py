"""AI 解读层的响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AnalysisOut(BaseModel):
    scope: str
    subject_key: str = ""
    title: str = ""
    summary: str = ""
    findings: list[dict] = Field(default_factory=list)
    actions: list[dict] = Field(default_factory=list)
    # 输出里出现、但在输入事实中找不到的数字。非空说明模型可能编了数，
    # 前端要把这个当作面板上的显式提示，而不是藏起来。
    cited_numbers: list[str] = Field(default_factory=list)
    provider: str = ""
    cached: bool = False
    stale: bool = False
    generated_at: str = ""
    # 数据边界说明（例如画像不含到馆数据）
    scope_note: str = ""
    # 仅阅读画像使用：样本是否足以支撑结论
    sufficient: bool | None = None

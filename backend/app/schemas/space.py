"""空间维度 API 模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SpaceOverviewOut(BaseModel):
    """空间数据集规模 + 已生成洞察数，用于看板顶部。"""

    seats: int = 0
    rooms: int = 0
    gate: int = 0
    readers: int = 0
    # 备考联盟登记数。**必须在这里声明** —— service 返回了它，但 schema 没这个
    # 字段时 Pydantic 会静默丢弃，概览页就永远看不到（与 by_predicate 同一类 bug）。
    exam: int = 0
    insights: int = 0
    # 数据边界说明，直接展示给使用者，避免把 40,000 当成全部读者。
    note: str = ""


class SpaceInsightOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    severity: str | None = "info"
    title: str
    detail: str | None = ""
    evidence: dict[str, Any] | None = None


class SpaceInsightReportOut(BaseModel):
    total: int
    by_severity: dict[str, int] = Field(default_factory=dict)
    items: list[SpaceInsightOut] = Field(default_factory=list)
    thresholds: dict[str, Any] = Field(default_factory=dict)


class CountItem(BaseModel):
    label: str
    count: int


class SeatUsageOut(BaseModel):
    """座位使用分布。全部是聚合值，不含任何个人信息。"""

    total: int = 0
    by_area: list[CountItem] = Field(default_factory=list)
    by_floor: list[CountItem] = Field(default_factory=list)
    by_slot: list[CountItem] = Field(default_factory=list)
    by_status: list[CountItem] = Field(default_factory=list)
    date_range: dict[str, str | None] = Field(default_factory=dict)


class RoomUsageItem(BaseModel):
    room: str
    bookings: int
    avg_members: float


class RoomUsageOut(BaseModel):
    total: int = 0
    rooms: list[RoomUsageItem] = Field(default_factory=list)
    by_slot: list[CountItem] = Field(default_factory=list)
    date_range: dict[str, str | None] = Field(default_factory=dict)


class DepartmentCoverageOut(BaseModel):
    """院系明细的覆盖率。

    明细列表是 Top-N，**不是全部**。不返回覆盖率，使用者（包括 AI 解读）会把
    「列出之和 < 总数」误判为数据缺失 —— 这个误判真实发生过一次，
    实际原因是 `limit` 截断，数据本身一条不缺。
    """

    distinct_departments: int = 0
    listed_departments: int = 0
    total_records: int = 0
    listed_records: int = 0
    other_departments_records: int = 0
    truncated: bool = False


class GateFlowOut(BaseModel):
    """门禁人流分布。"""

    total: int = 0
    by_hour: list[CountItem] = Field(default_factory=list)
    by_gate: list[CountItem] = Field(default_factory=list)
    by_department: list[CountItem] = Field(default_factory=list)
    department_coverage: DepartmentCoverageOut | None = None
    visit_stats: dict[str, Any] = Field(default_factory=dict)
    date_range: dict[str, str | None] = Field(default_factory=dict)


class SpaceThresholdsOut(BaseModel):
    """判定阈值，让页面上每条结论都可复核。"""

    peak_hour_ratio: float
    quiet_hour_ratio: float
    area_imbalance_ratio: float
    area_negligible_share: float
    timeout_rate_alert: float
    release_rate_alert: float
    room_underused_share: float

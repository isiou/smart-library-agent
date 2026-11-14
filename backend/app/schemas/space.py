"""空间使用分析的响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SpaceOverviewOut(BaseModel):
    """空间数据集规模与已生成结论数。"""

    seats: int = 0
    rooms: int = 0
    gate: int = 0
    readers: int = 0
    exam: int = 0
    insights: int = 0


class SpaceInsightOut(BaseModel):
    """一条空间使用分析结论。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    severity: str | None = "info"
    title: str
    detail: str | None = ""
    evidence: dict[str, Any] | None = None


class SpaceInsightReportOut(BaseModel):
    """空间使用分析结论报告。"""

    total: int
    by_severity: dict[str, int] = Field(default_factory=dict)
    items: list[SpaceInsightOut] = Field(default_factory=list)
    thresholds: dict[str, Any] = Field(default_factory=dict)


class CountItem(BaseModel):
    """一个标签及其计数。"""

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
    """一间研讨室的使用量。"""

    room: str
    bookings: int
    avg_members: float


class RoomUsageOut(BaseModel):
    """研讨室使用分布。"""

    total: int = 0
    rooms: list[RoomUsageItem] = Field(default_factory=list)
    by_slot: list[CountItem] = Field(default_factory=list)
    date_range: dict[str, str | None] = Field(default_factory=dict)


class DepartmentCoverageOut(BaseModel):
    """院系明细的覆盖率，明细是 Top-N 截断而非全量。"""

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

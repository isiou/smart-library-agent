"""馆藏空间布局 API 模型（v5.1 直角化手动描点几何）。

所有 UV 都是 0..1 的相对坐标，不是米；feature 是图上可见色块，
不是书架级坐标。`openAreas` 是统一的居中矩形叠加边界，不是楼板孔洞。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LegendOut(BaseModel):
    key: str
    label: str
    classes: list[str] = Field(default_factory=list)
    floor: int
    color: str
    kind: str | None = None


class OpenAreaOut(BaseModel):
    id: str
    label: str
    kind: str | None = None
    polygon_uv: list[list[float]] = Field(default_factory=list)
    trace_confidence: str = "low"
    note: str = ""


class LayoutFeatureOut(BaseModel):
    """原图上的一个色块/设施图元。"""

    id: str
    label: str
    type: str | None = None
    color: str
    trace_confidence: str = "low"
    polygon_uv: list[list[float]] | None = None
    anchor_uv: list[float] | None = None
    bbox_uv: list[float] | None = None
    semantic_zone_id: str | None = None
    rack_group: str | None = None
    note: str = ""


class LayoutZoneOut(BaseModel):
    """按分类语义聚合的一个或多个 feature。"""

    id: str
    label: str
    short_label: str
    subject: str = ""
    class_codes: list[str] = Field(default_factory=list)
    shelf_range_text: str = ""
    color: str
    trace_confidence: str = "low"
    feature_ids: list[str] = Field(default_factory=list)


class FloorOut(BaseModel):
    """一层楼的 v5.1 直角化示意平面。"""

    level: int
    name: str
    aspect: dict = Field(default_factory=dict)
    source_crop: dict = Field(default_factory=dict)
    footprint_uv: list[list[float]] = Field(default_factory=list)
    open_areas: list[OpenAreaOut] = Field(default_factory=list)
    zones: list[LayoutZoneOut] = Field(default_factory=list)
    features: list[LayoutFeatureOut] = Field(default_factory=list)


class LayoutOut(BaseModel):
    version: int
    source: str
    source_title: str
    note: str
    map_reference_date: str
    model_status: str = ""
    floors: list[FloorOut]
    legend: list[LegendOut]


class LegendBriefOut(BaseModel):
    key: str
    label: str
    color: str


class LocateAnchorOut(BaseModel):
    feature_id: str
    label: str
    anchor_uv: list[float]


class LocateOut(BaseModel):
    """索书号/馆藏地 → 示意位置。"""

    call_no: str | None = None
    matched: bool = False
    class_code: str | None = None
    class_prefix: str | None = None
    floor: int | None = None
    floor_name: str | None = None
    zone_id: str | None = None
    zone_label: str | None = None
    legend: LegendBriefOut | None = None
    shelf: int | None = None
    rack_label: str | None = None
    # 多色块学科区返回全部 feature 锚点；不生成虚假平均中心。
    feature_ids: list[str] = Field(default_factory=list)
    anchors: list[LocateAnchorOut] = Field(default_factory=list)
    anchor_uv: list[float] | None = None
    status: str = "unresolved"
    status_label: str = "无法确定"
    source: str = "none"
    confidence: str = "low"
    spatial_precision: str = "unresolved"
    requires_onsite_verification: bool = True
    map_reference_date: str = ""
    instruction: str = ""
    message: str = ""
    resolved_by: str | None = None


class ZoneCountOut(BaseModel):
    key: str
    count: int
    floor: int


class LayoutStatsOut(BaseModel):
    total: int
    zones: list[ZoneCountOut] = Field(default_factory=list)
    note: str = ""


__all__ = [
    "FloorOut",
    "LayoutFeatureOut",
    "LayoutOut",
    "LayoutStatsOut",
    "LayoutZoneOut",
    "LegendBriefOut",
    "LegendOut",
    "LocateAnchorOut",
    "LocateOut",
    "OpenAreaOut",
    "ZoneCountOut",
]

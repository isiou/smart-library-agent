"""馆藏空间布局的响应模型，UV 为 0..1 相对坐标。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LegendOut(BaseModel):
    """图例中的一项。"""

    key: str
    label: str
    classes: list[str] = Field(default_factory=list)
    floor: int
    color: str
    kind: str | None = None


class OpenAreaOut(BaseModel):
    """一个开敞区叠加边界。"""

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
    """四层布局与图例的完整载荷。"""

    version: int
    source: str
    source_title: str
    note: str
    map_reference_date: str
    model_status: str = ""
    floors: list[FloorOut]
    legend: list[LegendOut]


class LegendBriefOut(BaseModel):
    """定位结果引用的精简图例项。"""

    key: str
    label: str
    color: str


class LocateAnchorOut(BaseModel):
    """一个 feature 的定位锚点。"""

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
    """一个学科区的在馆册数。"""

    key: str
    count: int
    floor: int


class LayoutStatsOut(BaseModel):
    """各学科区在馆册数统计。"""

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

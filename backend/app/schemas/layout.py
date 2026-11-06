"""馆藏空间布局 API 模型。

楼层几何（轮廓、中庭、区块矩形）保持宽松类型：它们是建模数据，
前端按原样画图，后端不需要逐个字段校验形状。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LegendOut(BaseModel):
    """图例项：一个分类号区间对应一层楼的一段书架。"""

    key: str
    label: str
    classes: list[str] = Field(default_factory=list)
    shelves: list[int] = Field(default_factory=list)
    floor: int
    color: str


class LayoutBlockOut(BaseModel):
    """平面图上的一个书架区块。"""

    id: str
    legend: str
    rect: list[int]
    side: str
    shelves: list[int]


class AmenityOut(BaseModel):
    kind: str
    label: str
    at: list[int]


class RoomOut(BaseModel):
    label: str
    at: list[int]


class FloorOut(BaseModel):
    level: int
    name: str
    headline: str
    outline: list[list[int]]
    atrium: list[list[int]]
    blocks: list[LayoutBlockOut]
    amenities: list[AmenityOut] = Field(default_factory=list)
    rooms: list[RoomOut] = Field(default_factory=list)


class LayoutOut(BaseModel):
    """平面图页面的完整数据。"""

    version: int
    source: str
    source_title: str
    note: str
    floors: list[FloorOut]
    legend: list[LegendOut]


class LegendBriefOut(BaseModel):
    key: str
    label: str
    color: str


class LocateOut(BaseModel):
    """索书号 → 平面图位置。前端只认这一种结构。"""

    call_no: str | None = None
    matched: bool = False
    # `class` 是 Python 关键字，字段名加后缀；对外仍是同一个语义。
    class_code: str | None = None
    floor: int | None = None
    floor_name: str | None = None
    legend: LegendBriefOut | None = None
    shelves: dict[str, int] | None = None
    blocks: list[str] = Field(default_factory=list)
    # 精确架号，只在调用方提供了 OPAC 馆藏地原文时才有。
    shelf: int | None = None
    # class-range（按分类区间）| opac-shelf（按馆藏地原文）| none
    source: str = "none"
    message: str = ""


class ZoneCountOut(BaseModel):
    """某分类区段的在馆册数，用于在地图上标体量。"""

    key: str
    count: int
    floor: int


class LayoutStatsOut(BaseModel):
    total: int
    zones: list[ZoneCountOut] = Field(default_factory=list)
    note: str = ""


__all__ = [
    "AmenityOut",
    "FloorOut",
    "LayoutBlockOut",
    "LayoutOut",
    "LayoutStatsOut",
    "LegendBriefOut",
    "LegendOut",
    "LocateOut",
    "RoomOut",
    "ZoneCountOut",
]

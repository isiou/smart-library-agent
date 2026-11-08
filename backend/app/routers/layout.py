"""馆藏空间布局 API。

三个端点都是公开的：布局图本身就是图书馆官网公开的信息，不涉及任何读者数据。

  - `GET /floors`  四层原图描绘平面 + 分区/书架图元（页面首屏一次拿全）；
  - `GET /locate`  索书号/馆藏地 → 楼层 / 分区 / 目录架号；
  - `GET /stats`   各学科区的在馆册数（体量标注，首次计算后缓存）。
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book
from app.database.session import get_session
from app.schemas.layout import LayoutOut, LayoutStatsOut, LocateOut, ZoneCountOut
from app.services import layout_service as svc


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/layout", tags=["layout"])

# 分类册数缓存 60 秒：一次全表扫描（books 约 45 万行）要几百毫秒，没必要每次
# 进页面都跑；而它是「各分类区在馆册数」的体量标注，陈旧一分钟对展示口径可以
# 接受。单进程内直接读写模块变量，无需加锁 —— 最坏情况是并发时多算一次。
_STATS_TTL_SECONDS = 60.0
_stats_cache: tuple[float, LayoutStatsOut] | None = None


@router.get("/floors", response_model=LayoutOut)
async def get_floors() -> LayoutOut:
    """四层原图描绘平面、分区、书架图元与版本说明。"""
    return LayoutOut(**svc.floors_payload())


@router.get("/locate", response_model=LocateOut)
async def locate_book(
    call_no: str | None = Query(default=None, description="索书号，如 TM1/16"),
    shelf_text: str | None = Query(
        default=None,
        description="目录馆藏地原文，如「三楼嘉庚新书022架」；优先于分类号兜底",
    ),
    shelf_number: str | None = Query(
        default=None,
        description="目录给出的独立架号字段，如「022」或「46-60」；可与 shelf_text 一起或单独传入",
    ),
) -> LocateOut:
    """把索书号与目录馆藏地解析成示意位置。

    有目录馆藏地时优先使用其楼层与架号；只有索书号时按分类号推断楼层/分区。
    两类结果都不是书架级 XY 坐标，前端必须按 `status` 显示精度。
    """
    return LocateOut(**svc.locate(call_no, shelf_text, shelf_number))


@router.get("/stats", response_model=LayoutStatsOut)
async def get_stats(session: AsyncSession = Depends(get_session)) -> LayoutStatsOut:
    """各分类区段的在馆册数。

    按索书号前两位分组（一次全表扫描），再通过 v5.1 分区的分类代码
    归到学科区；单字母分组会把 `TP` 算进 `T`，所以必须先归一到 `classPrefix`。
    """
    global _stats_cache
    if _stats_cache is not None and time.monotonic() - _stats_cache[0] < _STATS_TTL_SECONDS:
        return _stats_cache[1]

    totals: dict[str, int] = {}
    total = 0
    class_to_zone = svc.class_zone_map()
    rows = await session.execute(
        select(func.upper(func.substr(Book.call_no, 1, 2)), func.count())
        .where(Book.call_no.is_not(None))
        .group_by(func.upper(func.substr(Book.call_no, 1, 2)))
    )
    for prefix, count in rows:
        if not prefix:
            continue
        total += int(count)
        code = svc.class_prefix_for_token(prefix)
        mapped = class_to_zone.get(code) if code else None
        if mapped:
            zone_id = mapped[1]
            totals[zone_id] = totals.get(zone_id, 0) + int(count)

    zones = [
        ZoneCountOut(key=item["key"], count=totals.get(item["key"], 0), floor=item["floor"])
        for item in svc.floors_payload()["legend"]
    ]
    _stats_cache = (
        time.monotonic(),
        LayoutStatsOut(
            total=total,
            zones=zones,
            note="按索书号分类号归入学科区；具体架位以馆藏目录和现场架标为准。",
        ),
    )
    return _stats_cache[1]


__all__: list[Any] = ["router"]

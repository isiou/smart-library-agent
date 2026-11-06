"""馆藏空间布局 API。

三个端点都是公开的：布局图本身就是图书馆官网公开的信息，不涉及任何读者数据。

  - `GET /floors`  四层平面几何 + 分类图例（页面首屏一次拿全）；
  - `GET /locate`  索书号 → 楼层 / 分类区 / 书架区间（可选精确架号）；
  - `GET /stats`   各分类区段的在馆册数（体量标注，首次计算后缓存）。
"""

from __future__ import annotations

import logging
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

# 分类册数只算一次：453 万行级的全表扫描没必要每次进页面都跑。
_stats_cache: LayoutStatsOut | None = None


@router.get("/floors", response_model=LayoutOut)
async def get_floors() -> LayoutOut:
    """四层平面几何与图例。"""
    return LayoutOut(**svc.floors_payload())


@router.get("/locate", response_model=LocateOut)
async def locate_book(
    call_no: str | None = Query(default=None, description="索书号，如 TM1/16"),
    shelf_text: str | None = Query(
        default=None,
        description="线上 OPAC 的馆藏地原文，如「四楼嘉庚新书45架」；给了就定位到具体架号",
    ),
) -> LocateOut:
    """把索书号解析成平面图上的位置。"""
    return LocateOut(**svc.locate(call_no, shelf_text))


@router.get("/stats", response_model=LayoutStatsOut)
async def get_stats(session: AsyncSession = Depends(get_session)) -> LayoutStatsOut:
    """各分类区段的在馆册数。

    按索书号前两位分组（一次全表扫描），再归到图例项：
    单字母分组会把 `TP`（计算机）算进 `T`（工业技术总论），两者在四楼是两段不同的书架。
    """
    global _stats_cache
    if _stats_cache is not None:
        return _stats_cache

    totals: dict[str, int] = {}
    total = 0
    rows = await session.execute(
        select(func.upper(func.substr(Book.call_no, 1, 2)), func.count())
        .where(Book.call_no.is_not(None))
        .group_by(func.upper(func.substr(Book.call_no, 1, 2)))
    )
    for prefix, count in rows:
        if not prefix:
            continue
        total += int(count)
        code = svc.parse_class(prefix)
        if not code:
            continue
        entry = svc._legend_by_class().get(code)
        if not entry:
            continue
        totals[entry["key"]] = totals.get(entry["key"], 0) + int(count)

    zones = [
        ZoneCountOut(key=item["key"], count=totals.get(item["key"], 0), floor=item["floor"])
        for item in svc.load_layout()["legend"]
    ]
    _stats_cache = LayoutStatsOut(
        total=total,
        zones=zones,
        note="按索书号前两位归类；未编号的少儿与期刊类不计入分类区间。",
    )
    return _stats_cache


__all__: list[Any] = ["router"]

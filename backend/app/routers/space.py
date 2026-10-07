"""空间维度 API（大赛四大维度之一：空间）。

数据来自图书馆开放数据的 4 份空间类数据集，全部是**历史快照**，不是实时数据。
页面上必须如实说明这一点 —— 它是空间改造决策的依据，不是「现在哪里有空位」。

权限：读取需登录（与特藏一致），重算需管理员。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    GateAccess,
    GateVisitCount,
    SeatReservation,
    SpaceInsight,
    StudyRoomReservation,
)
from app.database.session import get_session
from app.schemas.space import (
    CountItem,
    DepartmentCoverageOut,
    GateFlowOut,
    RoomUsageItem,
    RoomUsageOut,
    SeatUsageOut,
    SpaceInsightOut,
    SpaceInsightReportOut,
    SpaceOverviewOut,
    SpaceThresholdsOut,
)
from app.services import space_service as svc
from app.utils.auth import get_current_user, require_admin


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/space", tags=["space"])

# 数据边界：入馆人次表只覆盖 56,817 名读者里的 40,000 人。
# 这个说明会跟着 overview 一起返回，避免读者把 40,000 当成全体。
SCOPE_NOTE = (
    "空间数据为历史快照（座位预约 2022 年、门禁 2024 年、研讨室 2018 年起），"
    "不是实时数据。入馆人次表覆盖 40,000 名读者（源数据中其余行是空的），"
    "读者标识为匿名化占位值，因此所有结论均为分布级，不含个人信息。"
)


def _counts(rows) -> list[CountItem]:
    return [CountItem(label=str(label), count=int(count)) for label, count in rows if label]


def _thresholds_payload() -> dict:
    """七个判定阈值的统一载荷。

    ``/space/insights``、``/space/thresholds``、``/space/refresh`` 三处必须给出
    **同一份**阈值：只暴露其中几个，使用者就无法复核其余结论是怎么来的。
    """
    return {
        "peak_hour_ratio": svc.PEAK_HOUR_RATIO,
        "quiet_hour_ratio": svc.QUIET_HOUR_RATIO,
        "area_imbalance_ratio": svc.AREA_IMBALANCE_RATIO,
        "area_negligible_share": svc.AREA_NEGLIGIBLE_SHARE,
        "timeout_rate_alert": svc.TIMEOUT_RATE_ALERT,
        "release_rate_alert": svc.RELEASE_RATE_ALERT,
        "room_underused_share": svc.ROOM_UNDERUSED_SHARE,
    }


async def _date_range(session: AsyncSession, column) -> dict:
    row = (await session.execute(select(func.min(column), func.max(column)).where(column.is_not(None)))).one()
    lo, hi = row
    return {"from": str(lo) if lo else None, "to": str(hi) if hi else None}


@router.get("/overview", response_model=SpaceOverviewOut)
async def space_overview(
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    counts = await svc.overview_counts(session)
    insights = (await session.execute(select(func.count(SpaceInsight.id)))).scalar() or 0
    return SpaceOverviewOut(**counts, insights=insights, note=SCOPE_NOTE)


@router.get("/thresholds", response_model=SpaceThresholdsOut)
async def space_thresholds(_user=Depends(get_current_user)):
    """判定阈值，便于复核页面上每一条结论是怎么来的。"""
    return SpaceThresholdsOut(**_thresholds_payload())


@router.get("/insights", response_model=SpaceInsightReportOut)
async def space_insights(
    refresh: bool = Query(default=False, description="只做不落库的重算；不写数据库"),
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """空间洞察列表。

    默认读快照；`refresh=true` 会**在不落库的前提下**重算一份（GET 不写库）。
    重算要对四份空间数据集做全表聚合，因此额外要求管理员 ——
    一个查询参数不该让任意登录用户发起昂贵计算。
    要真正更新快照请用 ``POST /space/refresh``。
    """
    if refresh and getattr(_user, "role", None) != "admin":
        raise HTTPException(
            status_code=403,
            detail="重算空间洞察需要管理员权限；读取快照不需要。",
        )
    try:
        if refresh:
            drafts = await svc.analyze_space_usage(session, persist=False)
        else:
            rows = await svc.load_persisted_insights(session)
            drafts = [
                svc.SpaceInsightDraft(
                    kind=r.kind,
                    severity=r.severity or "info",
                    title=r.title,
                    detail=r.detail or "",
                    evidence=r.evidence or {},
                )
                for r in rows
            ]
    except Exception as exc:
        logger.exception("space analysis failed")
        raise HTTPException(status_code=503, detail=f"空间分析失败：{exc}") from exc

    by_severity: dict[str, int] = {}
    for d in drafts:
        by_severity[d.severity] = by_severity.get(d.severity, 0) + 1
    return SpaceInsightReportOut(
        total=len(drafts),
        by_severity=by_severity,
        items=[SpaceInsightOut(id=i, **d.__dict__) for i, d in enumerate(drafts)],
        thresholds=_thresholds_payload(),
    )


@router.post("/refresh", response_model=SpaceInsightReportOut)
async def space_refresh(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """显式重算。写入操作，因此不放在 GET 里。"""
    drafts = await svc.analyze_space_usage(session, persist=True)
    by_severity: dict[str, int] = {}
    for d in drafts:
        by_severity[d.severity] = by_severity.get(d.severity, 0) + 1
    return SpaceInsightReportOut(
        total=len(drafts),
        by_severity=by_severity,
        items=[SpaceInsightOut(id=i, **d.__dict__) for i, d in enumerate(drafts)],
        thresholds=_thresholds_payload(),
    )


@router.get("/seats", response_model=SeatUsageOut)
async def seat_usage(
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """座位使用分布：区域 / 楼层 / 时段 / 状态。全部是聚合计数。"""
    total = (await session.execute(select(func.count(SeatReservation.id)))).scalar() or 0

    by_area = (
        await session.execute(
            select(SeatReservation.area, func.count(SeatReservation.id))
            .where(SeatReservation.area.is_not(None), SeatReservation.area != "")
            .group_by(SeatReservation.area)
            .order_by(func.count(SeatReservation.id).desc())
        )
    ).all()
    by_floor = (
        await session.execute(
            select(SeatReservation.floor, func.count(SeatReservation.id))
            .where(SeatReservation.floor.is_not(None), SeatReservation.floor != "")
            .group_by(SeatReservation.floor)
            .order_by(SeatReservation.floor)
        )
    ).all()
    by_slot = (
        await session.execute(
            select(SeatReservation.time_slot, func.count(SeatReservation.id))
            .where(SeatReservation.time_slot.is_not(None), SeatReservation.time_slot != "")
            .group_by(SeatReservation.time_slot)
            .order_by(SeatReservation.time_slot)
        )
    ).all()
    by_status = (
        await session.execute(
            select(SeatReservation.status, func.count(SeatReservation.id)).group_by(SeatReservation.status)
        )
    ).all()

    return SeatUsageOut(
        total=total,
        by_area=_counts(by_area),
        by_floor=_counts(by_floor),
        by_slot=_counts(by_slot),
        by_status=_counts(by_status),
        date_range=await _date_range(session, SeatReservation.reserve_date),
    )


@router.get("/rooms", response_model=RoomUsageOut)
async def room_usage(
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """研讨室使用分布：每间预约量 + 平均到组人数。"""
    total = (await session.execute(select(func.count(StudyRoomReservation.id)))).scalar() or 0
    rooms = await svc._room_usage(session)
    by_slot = (
        await session.execute(
            select(StudyRoomReservation.time_slot, func.count(StudyRoomReservation.id))
            .where(
                StudyRoomReservation.time_slot.is_not(None),
                StudyRoomReservation.time_slot != "",
            )
            .group_by(StudyRoomReservation.time_slot)
            .order_by(StudyRoomReservation.time_slot)
        )
    ).all()
    return RoomUsageOut(
        total=total,
        rooms=[RoomUsageItem(**r) for r in rooms],
        by_slot=_counts(by_slot),
        date_range=await _date_range(session, StudyRoomReservation.reserve_date),
    )


@router.get("/gate", response_model=GateFlowOut)
async def gate_flow(
    department_limit: int = Query(default=10, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """门禁人流分布：小时 / 通道 / 院系 + 到馆频次结构。"""
    total = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
    by_hour = await svc._gate_by_hour(session)
    by_gate = await svc._gate_by_gate(session)
    dept = await svc._gate_by_department(session, limit=department_limit)
    return GateFlowOut(
        total=total,
        by_hour=[CountItem(label=f"{h['hour']}:00", count=h["count"]) for h in by_hour],
        by_gate=_counts([(g["gate"], g["count"]) for g in by_gate]),
        by_department=_counts([(d["department"], d["count"]) for d in dept["listed"]]),
        # 明细是**截断**的。不把覆盖率一起返回，使用者会以为差额是数据缺失
        # （AI 解读就曾这样误判）。前端据此显示「前 N / 共 M 个院系」。
        department_coverage=DepartmentCoverageOut(
            distinct_departments=dept["distinct_departments"],
            listed_departments=dept["listed_departments"],
            total_records=dept["total_records"],
            listed_records=dept["listed_records"],
            other_departments_records=dept["other_departments_records"],
            truncated=dept["truncated"],
        ),
        visit_stats=await svc._visit_stats(session),
        date_range=await _date_range(session, GateAccess.accessed_at),
    )


@router.get("/readers/top", response_model=list[CountItem])
async def top_readers_by_department(
    limit: int = Query(default=15, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """院系到馆总量（来自入馆人次表）。

    注意：这是**院系级**汇总，不是个人排行 —— 读者标识是匿名占位值，
    任何「个人借阅/到馆排行」都会是错的。
    """
    rows = (
        await session.execute(
            select(GateVisitCount.department, func.sum(GateVisitCount.visit_count))
            .where(GateVisitCount.department.is_not(None), GateVisitCount.department != "")
            .group_by(GateVisitCount.department)
            .order_by(func.sum(GateVisitCount.visit_count).desc())
            .limit(limit)
        )
    ).all()
    return _counts([(d, int(s or 0)) for d, s in rows])

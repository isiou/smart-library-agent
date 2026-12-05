"""空间使用分析端点"""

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
from app.utils.auth import get_current_user, is_admin, require_admin


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/space", tags=["space"])


def _counts(rows) -> list[CountItem]:
    """将分组计数行转换为响应项"""
    return [CountItem(label=str(label), count=int(count)) for label, count in rows if label]


def _thresholds_payload() -> dict:
    """构造判定阈值载荷"""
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
    """查询日期列的最小最大值"""
    row = (await session.execute(select(func.min(column), func.max(column)).where(column.is_not(None)))).one()
    lo, hi = row
    return {"from": str(lo) if lo else None, "to": str(hi) if hi else None}


@router.get("/overview", response_model=SpaceOverviewOut)
async def space_overview(
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """查询空间使用分析概览计数

    Args:
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果
    """
    counts = await svc.overview_counts(session)
    insights = (await session.execute(select(func.count(SpaceInsight.id)))).scalar() or 0
    return SpaceOverviewOut(**counts, insights=insights)


@router.get("/thresholds", response_model=SpaceThresholdsOut)
async def space_thresholds(_user=Depends(get_current_user)):
    """查询空间分析判定阈值

    Args:
        _user: 参数值

    Returns:
        处理结果
    """
    return SpaceThresholdsOut(**_thresholds_payload())


@router.get("/insights", response_model=SpaceInsightReportOut)
async def space_insights(
    refresh: bool = Query(default=False, description="只做不落库的重算；不写数据库"),
    session: AsyncSession = Depends(get_session),
    _user=Depends(get_current_user),
):
    """查询空间分析结论

    Args:
        refresh: 是否只重算不落库
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if refresh and not is_admin(_user):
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
        raise HTTPException(status_code=503, detail="空间分析暂时不可用，请稍后重试。") from exc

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
    """重算空间分析并落库

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    try:
        drafts = await svc.analyze_space_usage(session, persist=True)
    except Exception as exc:
        logger.exception("space analysis refresh failed")
        raise HTTPException(status_code=503, detail="空间分析暂时不可用，请稍后重试。") from exc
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
    """查询座位使用分布

    Args:
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果
    """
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
    """查询研讨室使用分布

    Args:
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果
    """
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
    """查询门禁人流分布

    Args:
        department_limit: 整数结果
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果
    """
    total = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
    by_hour = await svc._gate_by_hour(session)
    by_gate = await svc._gate_by_gate(session)
    dept = await svc._gate_by_department(session, limit=department_limit)
    return GateFlowOut(
        total=total,
        by_hour=[CountItem(label=f"{h['hour']}:00", count=h["count"]) for h in by_hour],
        by_gate=_counts([(g["gate"], g["count"]) for g in by_gate]),
        by_department=_counts([(d["department"], d["count"]) for d in dept["listed"]]),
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
    """查询院系级到馆总量

    Args:
        limit: 整数结果
        session: 会话参数
        _user: 参数值

    Returns:
        处理结果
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

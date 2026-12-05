"""馆藏分析端点，覆盖采购缺口、闲置复本与编目重复"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.schemas.special_collection import (
    CollectionOverviewOut,
    InsightKindOut,
    InsightOut,
    InsightReportOut,
)
from app.services import collection_insight_service as cis
from app.utils.auth import require_admin
from app.utils.datetimes import as_local_iso, now_local_iso


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/insights", tags=["insights"])


def _report(insights: list[cis.Insight], generated_at: str | None = None) -> InsightReportOut:
    """将分析结果组装为报告响应"""
    counts: dict[str, int] = {}
    for insight in insights:
        counts[insight.kind] = counts.get(insight.kind, 0) + 1
    return InsightReportOut(
        generated_at=generated_at or now_local_iso(),
        total=len(insights),
        counts=counts,
        items=[InsightOut(**i.to_dict()) for i in insights],
        kinds=[InsightKindOut(**kind) for kind in cis.kind_definitions()],
        ownership_note=cis.ownership_note(),
        limitation_note=cis.LIMITATION_NOTE,
    )


@router.get("/collection", response_model=InsightReportOut)
async def collection_report(
    kind: str = Query(default=""),
    refresh: bool = Query(default=False, description="只做不落库的重算；不写数据库"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询馆藏分析报告，默认只读上次快照

    Args:
        kind: 类别过滤，refresh 时仅限本服务自有类别，否则 422
        refresh: 布尔结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if refresh and kind and kind not in cis.OWNED_KINDS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"kind={kind!r} 不归本服务负责；可选：{', '.join(cis.OWNED_KINDS)}。"
                "category_gap / borrowed_hot 来自开放数据导入，只能读快照。"
            ),
        )

    generated_at = None
    try:
        if refresh:
            insights = await cis.run_analysis(session, persist=False, kinds=(kind,) if kind else None)
        else:
            rows = await cis.load_persisted(session)
            newest = max((row.created_at for row in rows), default=None)
            generated_at = as_local_iso(newest) if newest else None
            insights = [
                cis.Insight(
                    kind=row.kind,
                    severity=row.severity or "info",
                    title=row.title,
                    detail=row.detail or "",
                    evidence=row.evidence or {},
                )
                for row in rows
            ]
    except Exception as exc:
        logger.exception("collection analysis failed")
        raise HTTPException(status_code=503, detail="馆藏分析暂时不可用，请稍后重试。") from exc

    if kind:
        insights = [i for i in insights if i.kind == kind]
    return _report(insights, generated_at)


@router.get("/collection/overview", response_model=CollectionOverviewOut)
async def collection_overview(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询馆藏与流通总量，仅做只读标量聚合

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    try:
        metrics = await cis.overview_metrics(session)
    except Exception as exc:
        logger.exception("collection overview failed")
        raise HTTPException(status_code=503, detail="馆藏概览统计失败") from exc
    return CollectionOverviewOut(**metrics)


@router.get("/collection/summary")
async def collection_summary(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询上一份快照的分类计数供仪表盘使用

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    return {"counts": await cis.summary_counts(session)}


@router.post("/collection/refresh", response_model=InsightReportOut)
async def refresh_collection(
    kind: str = Query(default="", description="只重算该类别；留空表示全部"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """显式触发一次馆藏分析并落库

    Args:
        kind: 限定重算与替换的类别，非自有类别返回 422
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if kind and kind not in cis.OWNED_KINDS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"kind={kind!r} 不归本服务负责；可选：{', '.join(cis.OWNED_KINDS)}。"
                "category_gap / borrowed_hot 来自开放数据导入"
                "（scripts/import_lib_data.py --dataset borrowings）。"
            ),
        )
    try:
        insights = await cis.run_analysis(session, persist=True, kinds=(kind,) if kind else None)
    except Exception as exc:
        logger.exception("collection analysis refresh failed")
        raise HTTPException(status_code=503, detail="馆藏分析暂时不可用，请稍后重试。") from exc
    return _report(insights)


@router.get("/thresholds")
async def thresholds(
    _admin=Depends(require_admin),
):
    """返回当前判定阈值供复核分析结论

    Args:
        _admin: 参数值

    Returns:
        处理结果
    """
    return {
        "idle_days": cis.IDLE_DAYS,
        "active_days": cis.ACTIVE_DAYS,
        "high_demand_borrows": cis.HIGH_DEMAND_BORROWS,
        "low_copies": cis.LOW_COPIES,
        "fields": [
            {
                "key": "active_days",
                "label": "统计窗口",
                "value": f"近 {cis.ACTIVE_DAYS} 天",
            },
            {
                "key": "high_demand_borrows",
                "label": "高需求",
                "value": f"借阅 ≥ {cis.HIGH_DEMAND_BORROWS} 次",
            },
            {
                "key": "low_copies",
                "label": "供给不足",
                "value": f"复本 ≤ {cis.LOW_COPIES} 册",
            },
            {
                "key": "idle_days",
                "label": "闲置",
                "value": f"≥ {cis.IDLE_DAYS} 天未借阅",
            },
        ],
        "note": (
            "指标仅基于借阅记录，不含馆内阅览、破损与丢失情况；"
            "闲置判定使用最后一次借阅时间，从未借阅的图书直接计入闲置"
        ),
    }

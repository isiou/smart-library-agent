"""馆藏管理智能体接口（Tier 2.7）。

赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点」。

「破损检测」需要 RFID/图像硬件，本系统没有，因此这里做的是**数据侧盘点**：
用借阅与馆藏数据发现采购缺口、闲置复本与编目重复。这些是图书馆实际用来做
采购与剔旧决策的指标，全部基于库内已有数据，不依赖任何新硬件。
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.schemas.special_collection import InsightOut, InsightReportOut
from app.services import collection_insight_service as cis
from app.utils.auth import require_admin


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/insights", tags=["insights"])


def _report(insights: list[cis.Insight]) -> InsightReportOut:
    counts: dict[str, int] = {}
    for insight in insights:
        counts[insight.kind] = counts.get(insight.kind, 0) + 1
    return InsightReportOut(
        generated_at=datetime.now(UTC).isoformat(),
        total=len(insights),
        counts=counts,
        items=[InsightOut(**i.to_dict()) for i in insights],
    )


@router.get("/collection", response_model=InsightReportOut)
async def collection_report(
    kind: str = Query(default=""),
    refresh: bool = Query(
        default=False,
        description=(
            "重新分析并覆盖快照。默认 false：读取上次结果。一次全量分析会写库，"
            "不应该由一个 GET 在每次打开页面时隐式触发。"
        ),
    ),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """馆藏分析报告（采购建议 / 闲置盘点 / 编目重复 / 结构性缺口）。

    默认读取上次的快照；要重新计算请显式传 ``refresh=true``，或调用
    ``POST /insights/collection/refresh``（前端「重新分析」按钮走这个）。
    """
    try:
        if refresh:
            insights = await cis.run_analysis(session, persist=True)
        else:
            rows = await cis.load_persisted(session)
            if not rows:
                # First ever visit: nothing cached, so compute once.
                insights = await cis.run_analysis(session, persist=True)
            else:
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
        raise HTTPException(status_code=503, detail=f"馆藏分析失败：{exc}") from exc

    if kind:
        insights = [i for i in insights if i.kind == kind]
    return _report(insights)


@router.get("/collection/summary")
async def collection_summary(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """上一份快照的分类计数（不重新分析，用于仪表盘）。"""
    return {"counts": await cis.summary_counts(session)}


@router.post("/collection/refresh", response_model=InsightReportOut)
async def refresh_collection(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """显式触发一次分析（与 GET 的 refresh=true 等价，便于按按钮触发）。"""
    insights = await cis.run_analysis(session, persist=True)
    return _report(insights)


@router.get("/thresholds")
async def thresholds(
    _admin=Depends(require_admin),
):
    """当前使用的判定阈值——让结论可解释、可复核。"""
    return {
        "idle_days": cis.IDLE_DAYS,
        "active_days": cis.ACTIVE_DAYS,
        "high_demand_borrows": cis.HIGH_DEMAND_BORROWS,
        "low_copies": cis.LOW_COPIES,
        "category_gap_ratio": cis.CATEGORY_GAP_RATIO,
        "note": (
            "指标仅基于借阅记录，不含馆内阅览、破损与丢失情况；"
            "闲置判定使用最后一次借阅时间，从未借阅的图书直接计入闲置。"
        ),
    }

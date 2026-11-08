"""馆藏管理智能体接口（Tier 2.7）。

赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点」。

「破损检测」需要 RFID/图像硬件，本系统没有，因此这里做的是数据侧盘点：
用借阅与馆藏数据发现采购缺口、闲置复本与编目重复。这些是图书馆实际用来做
采购与剔旧决策的指标，全部基于库内已有数据，不依赖任何新硬件。
"""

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
    """馆藏分析报告（采购建议 / 闲置盘点 / 编目重复）。

    默认只读上次的快照，此时 `kind` 可以指向任意已落库的类别，包括开放数据导入
    写入的 `category_gap` 与 `borrowed_hot`。

    `refresh=true` 只在不落库的前提下重算（GET 不写库），此时 `kind` 会下传给服务层
    收窄聚合查询，且必须归本服务负责 —— 否则返回 422，而不是静默给一份少了那一类的
    报告。要真正更新快照请调用 POST /insights/collection/refresh。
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
            # `generated_at` 是快照生成时间，不是本次请求时间；读快照时取行的
            # 最大 created_at，否则一周前的快照会显示成“刚刚生成”。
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
    """馆藏与流通总量（只读标量聚合，不触发分析、不写库）。"""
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
    """上一份快照的分类计数（不重新分析，用于仪表盘）。"""
    return {"counts": await cis.summary_counts(session)}


@router.post("/collection/refresh", response_model=InsightReportOut)
async def refresh_collection(
    kind: str = Query(default="", description="只重算该类别；留空表示全部"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """显式触发一次分析并落库。

    `kind` 是真的限定：被排除的类别既不执行聚合查询，也不被删除重建，
    因此只刷新 `purchase` 不会顺带覆盖闲置与编目结论。

    `category_gap` / `borrowed_hot` 不归本服务（它们来自开放数据导入），
    传进来会得到 422 —— 否则调用方以为按类别刷新了，实际那一类被静默丢掉。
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
        # 与上方 GET 分支同一口径：分析失败是「依赖不可用」，返回 503 + 固定文案，
        # 异常原文只进日志（含 SQL 与表结构细节），不拼进 detail。
        logger.exception("collection analysis refresh failed")
        raise HTTPException(status_code=503, detail="馆藏分析暂时不可用，请稍后重试。") from exc
    return _report(insights)


@router.get("/thresholds")
async def thresholds(
    _admin=Depends(require_admin),
):
    """当前使用的判定阈值 —— 让结论可解释、可复核。

    只列出本服务真正使用的阈值。`category_gap_ratio` 不在其中：本服务不产出
    `category_gap`，那条归开放数据导入 `lib_book_service` 所有。
    """
    return {
        "idle_days": cis.IDLE_DAYS,
        "active_days": cis.ACTIVE_DAYS,
        "high_demand_borrows": cis.HIGH_DEMAND_BORROWS,
        "low_copies": cis.LOW_COPIES,
        "fields": [
            {"key": "active_days", "label": "统计窗口", "value": f"近 {cis.ACTIVE_DAYS} 天"},
            {
                "key": "high_demand_borrows",
                "label": "高需求",
                "value": f"借阅 ≥ {cis.HIGH_DEMAND_BORROWS} 次",
            },
            {"key": "low_copies", "label": "供给不足", "value": f"复本 ≤ {cis.LOW_COPIES} 册"},
            {"key": "idle_days", "label": "闲置", "value": f"≥ {cis.IDLE_DAYS} 天未借阅"},
        ],
        "note": (
            "指标仅基于借阅记录，不含馆内阅览、破损与丢失情况；"
            "闲置判定使用最后一次借阅时间，从未借阅的图书直接计入闲置"
        ),
    }

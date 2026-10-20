"""馆藏管理智能体工具（Tier 2.7）。

把馆藏数据分析（采购建议 / 数据侧盘点）暴露给 Agent，使"馆藏管理智能体"这一赛题
方向在对话中可被演示：读者或馆员可以直接问「哪些书该补充复本」「馆藏有什么问题」。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.database.session import async_session
from app.services import collection_insight_service as cis
from app.utils.context import current_user_id


logger = logging.getLogger(__name__)

_KIND_LABELS = {
    "purchase": "采购建议",
    "idle": "闲置盘点",
    "duplicate": "编目重复",
}


@tool
async def collection_insights(kind: str = "") -> str:
    """用途：依据馆藏与借阅数据分析采购建议、闲置和重复编目。
    适用场景：馆员咨询馆藏运营，或读者询问馆藏结构与资源缺口时调用。
    参数：kind 可选限定 purchase（采购）、idle（闲置）或 duplicate（重复）。
    边界：需要登录；仅依据现有馆藏和借阅记录，不代表馆内阅览、破损或丢失情况。
         分类缺口（category_gap）与热门题名（borrowed_hot）由开放数据导入生成，
         不在本工具的重算范围内；需要时请查看「馆藏分析」页面。
    """
    uid = current_user_id.get()
    if uid is None:
        return "馆藏分析需要登录后使用。"

    want = (kind or "").strip().lower()
    if want and want not in _KIND_LABELS:
        return (
            "kind 参数无效，可选 purchase、idle 或 duplicate；"
            "分类缺口与热门题名由开放数据导入生成，请查看「馆藏分析」页面。"
        )

    try:
        async with async_session() as session:
            # persist=False：一次全量重算属于破坏性操作，必须由显式 POST 或按钮触发
            # （POST /api/v1/insights/collection/refresh），不能由一句对话隐式引发。
            # 这里只读地算一份快照返回给模型。
            # kind 下传给服务层：只问采购时不该执行闲置与编目那两条全表聚合。
            insights = await cis.run_analysis(session, persist=False, kinds=(want,) if want else None)
    except Exception as exc:
        logger.exception("collection analysis failed")
        return f"馆藏分析失败：{exc}"

    if want:
        insights = [i for i in insights if i.kind == want]
    if not insights:
        return "当前馆藏数据未发现明显问题（无高需求低供给、无长期闲置、无重复编目）。"

    lines = [f"馆藏分析结论（共 {len(insights)} 条）：", ""]
    for i, insight in enumerate(insights[:12], 1):
        label = _KIND_LABELS.get(insight.kind, insight.kind)
        lines.append(f"{i}. [{label}] {insight.title}")
        lines.append(f"   {insight.detail}")
        lines.append("")
    lines.append(
        "请在回答中区分「数据支持的结论」与「建议动作」，"
        "并说明这些指标基于借阅记录，不包含馆内阅览与破损情况。"
    )
    return "\n".join(lines)


collection_insights_tool = collection_insights

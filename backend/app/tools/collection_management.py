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
    "category_gap": "结构性缺口",
}


@tool
async def collection_insights(kind: str = "") -> str:
    """分析馆藏数据，给出采购建议与馆藏盘点结论。

    适用场景：馆员询问"哪些书需要补充""馆藏结构有什么问题"；
    读者询问"图书馆某类书是不是太少了"。仅基于借阅与馆藏数据，不需要硬件。

    Args:
        kind: 可选，只看某一类：purchase（采购）/ idle（闲置）/ duplicate（重复）/ category_gap（结构缺口）。
    """
    uid = current_user_id.get()
    if uid is None:
        return "馆藏分析需要登录后使用。"

    want = (kind or "").strip().lower()

    try:
        async with async_session() as session:
            insights = await cis.run_analysis(session, persist=True)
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

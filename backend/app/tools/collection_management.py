"""馆藏分析工具（Tier 2）。

把馆藏分析（采购建议 / 数据侧盘点）暴露给 Agent，读者或馆员可以直接问
「哪些书该补充复本」「馆藏有什么问题」。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.database.session import async_session
from app.services import collection_insight_service as cis
from app.tools.arguments import clean_text
from app.utils.context import current_user_id, current_user_role


logger = logging.getLogger(__name__)

_KIND_LABELS = {kind.key: kind.label for kind in cis.KIND_DEFINITIONS if kind.source == "owned"}


@tool
async def get_collection_insights(kind: str = "") -> str:
    """
    工具作用：读取馆藏分析结论，包括采购建议、闲置复本与编目重复。
    使用条件：读者或馆员询问馆藏运营、采购决策或馆藏结构性问题时调用。查某类书的位置改用 `search_books`；分类缺口与热门题名由开放数据导入，不在本工具范围。
    参数与可选：`kind` 可取 `purchase`、`idle` 或 `duplicate`，留空返回全部三类。
    返回值：返回结论与依据；回答时必须区分“数据支持的结论”与“建议动作”。
    失败与边界：需要管理员权限；读取最近一次馆藏分析快照，不因一句对话触发全量重算；只基于馆藏与借阅记录，不含馆内阅览、破损与丢失。
    """
    uid = current_user_id.get()
    if uid is None:
        return "馆藏分析需要登录后使用。"
    role = current_user_role.get()
    if role is not None and role != "admin":
        return "馆藏分析仅管理员可用。"

    want = clean_text(kind).lower()
    if want and want not in _KIND_LABELS:
        return (
            "kind 参数无效：可选 `purchase`、`idle` 或 `duplicate`。"
            "分类缺口与热门题名由开放数据导入生成，请查看「馆藏分析」页面。"
        )

    try:
        async with async_session() as session:
            # 默认读取最近一次分析快照：GET /insights/collection 已经确立了
            # 「快照优先」的语义，对话工具没有必要为同一批 SQL 聚合再算一遍。
            # 快照缺少本工具负责的类别（或缺少调用方指定的类别）时才只读重算。
            insights = [i for i in await cis.load_persisted(session) if i.kind in _KIND_LABELS]
            if not insights or (want and not any(i.kind == want for i in insights)):
                insights = await cis.run_analysis(session, persist=False, kinds=(want,) if want else None)
    except Exception:
        logger.exception("collection analysis failed")
        return "馆藏分析暂时不可用，请稍后重试。"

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


get_collection_insights_tool = get_collection_insights

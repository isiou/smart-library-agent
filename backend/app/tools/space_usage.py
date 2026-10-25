"""空间维度智能体工具（大赛四大维度之一：空间）。

把空间使用分析暴露给 Agent，使「空间」这一维度在对话中可被演示：
可以问「图书馆什么时候人最多」「哪个区域座位最紧张」「研讨室够用吗」。

只产出分布级结论。开放数据里的读者标识是匿名化占位值
（56,817 行只有 5,183 个唯一 ID，78.1% 对应多个院系），所以任何
「某位读者」的结论都是错的，工具也绝不返回个人信息。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.database.session import async_session
from app.services import space_service as svc
from app.utils.context import current_user_id


logger = logging.getLogger(__name__)

_KIND_LABELS = {
    "peak_hours": "入馆高峰",
    "area_imbalance": "区域分布",
    "slot_demand": "时段需求",
    "timeout_rate": "使用纪律",
    "room_utilization": "研讨室利用",
    "gate_flow": "到馆频次",
    # docstring 里列出了 `exam_prep`，映射表却漏了它，于是模型按文档筛选出来的
    # 那条结论会渲染成英文 key「[exam_prep]」。这条正是备考专区的依据
    # （63.5% 的备考学生登记过不止一次），不该以未翻译的形式出现在回答里。
    "exam_prep": "备考群体",
}


@tool
async def space_utilization(kind: str = "") -> str:
    """用途：分析历史空间数据中的入馆高峰、座位分布、时段需求与研讨室利用。
    适用：空间使用规律、区域失衡、研讨室利用率、备考空间规划。
    不适用：实时空位查询（数据是历史快照）；个人到馆记录不提供。
    参数：kind 可选 peak_hours、area_imbalance、slot_demand、timeout_rate、room_utilization、gate_flow 或 exam_prep。
    返回：分布级结论与可复核阈值，需区分结论与建议动作。
    边界：需登录；输出楼层 / 区域 / 时段级分布，绝不输出针对个人的结论。
    """
    uid = current_user_id.get()
    if uid is None:
        return "空间使用分析需要登录后使用。"

    want = (kind or "").strip().lower()

    try:
        async with async_session() as session:
            counts = await svc.overview_counts(session)
            # `persist=False`：`analyze_space_usage(persist=True)` 会先
            # `delete(SpaceInsight)` 再重写整张表，而那是显式入口
            # `POST /api/v1/space/refresh` 的职责。工具只读地算一份快照。
            drafts = await svc.analyze_space_usage(session, persist=False)
    except Exception as exc:
        logger.exception("space analysis failed")
        return f"空间分析失败：{exc}"

    if not counts.get("gate") and not counts.get("seats"):
        return (
            "空间数据尚未导入。请先运行：\n"
            "  .venv/Scripts/python.exe scripts/import_lib_data.py --dataset space"
        )

    if want:
        drafts = [d for d in drafts if d.kind == want]
    if not drafts:
        return "当前空间数据未发现需要关注的问题。"

    lines = [
        "空间使用分析（历史快照，不是实时数据）：",
        f"  座位预约 {counts['seats']:,} 条 · 研讨室预约 {counts['rooms']:,} 条 · "
        f"门禁刷卡 {counts['gate']:,} 次 · 入馆人次覆盖 {counts['readers']:,} 人",
        "",
    ]
    for i, draft in enumerate(drafts[:10], 1):
        label = _KIND_LABELS.get(draft.kind, draft.kind)
        lines.append(f"{i}. [{label}] {draft.title}")
        lines.append(f"   {draft.detail}")
        lines.append("")

    lines.append(
        "回答时请说明：① 这些是历史快照数据，不代表当前实时空位；"
        "② 结论是楼层/区域/时段/院系级的分布，不是针对某个人的；"
        "③ 给出建议时区分「数据支持的结论」与「建议动作」。"
    )
    return "\n".join(lines)


space_utilization_tool = space_utilization

"""空间使用分析工具：向 Agent 暴露分布级结论，绝不返回个人信息。"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.database.session import async_session
from app.services import space_service as svc
from app.tools.arguments import clean_text
from app.utils.context import current_user_id, current_user_role


logger = logging.getLogger(__name__)

_KIND_LABELS = {
    "peak_hours": "入馆高峰",
    "area_imbalance": "区域分布",
    "slot_demand": "时段需求",
    "timeout_rate": "使用纪律",
    "room_utilization": "研讨室利用",
    "gate_flow": "到馆频次",
    "exam_prep": "备考群体",
}


@tool
async def get_space_utilization(kind: str = "") -> str:
    """
    工具作用：读取历史空间数据中的入馆高峰、座位分布、时段需求与研讨室利用结论。
    使用条件：读者或馆员询问空间使用规律、区域失衡、研讨室利用率或备考空间规划时调用。实时空位查询与个人到馆记录不在本工具范围。
    参数与可选：`kind` 可取 `peak_hours`、`area_imbalance`、`slot_demand`、`timeout_rate`、`room_utilization`、`gate_flow` 或 `exam_prep`，留空返回全部结论。
    返回值：返回分布级结论与可复核阈值；回答时必须区分“数据支持的结论”与“建议动作”。
    失败与边界：需要管理员权限；读取最近一次空间分析快照，不因一句对话触发全量重算；只输出楼层、区域、时段或院系级分布，绝不输出针对个人的结论。
    """
    uid = current_user_id.get()
    if uid is None:
        return "空间使用分析需要登录后使用。"
    role = current_user_role.get()
    if role is not None and role != "admin":
        return "空间使用分析仅管理员可用。"

    want = clean_text(kind).lower()
    if want and want not in _KIND_LABELS:
        return "kind 参数无效：可选 " + "、".join(f"`{key}`" for key in _KIND_LABELS) + "。"

    try:
        async with async_session() as session:
            counts = await svc.overview_counts(session)
            # 优先读已落库快照，快照不存在才只读重算；替换快照只走 POST /space/refresh。
            drafts = await svc.load_persisted_insights(session)
            if not drafts:
                drafts = await svc.analyze_space_usage(session, persist=False)
    except Exception:
        logger.exception("space analysis failed")
        return "空间使用分析暂时不可用，请稍后重试。"

    if not counts.get("gate") and not counts.get("seats"):
        return "空间数据尚未导入。请联系管理员完成空间数据导入后再查询。"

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

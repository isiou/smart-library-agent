"""活动查询工具。

把活动中心暴露给 Agent，使读者可以在对话里问「最近有什么活动」「有没有讲座」。

只返回已发布的活动。草稿是抓取导入后待管理员核对的，时间地点可能抽错 ——
如果助手能把草稿念给学生听，那「抓取内容先入草稿」这道防线就形同虚设。
这个工具是学生视角的入口，所以必须与页面的可见性规则完全一致。
"""

from __future__ import annotations

import logging
from datetime import datetime

from langchain_core.tools import tool

from app.database.session import async_session
from app.services import activity_service as svc
from app.utils.datetimes import now_local_naive


logger = logging.getLogger(__name__)

_MAX_ROWS = 10


def _when_label(start: datetime | None, end: datetime | None, now: datetime) -> str:
    """给出人类可读的状态说法，模型不必自己算。"""
    if start is None:
        return "时间待定"
    # naive/aware 混用会让比较抛 TypeError —— start 从库里出来是 naive 的。
    ref = now.replace(tzinfo=None) if start.tzinfo is None else now
    if start > ref:
        return "即将开始"
    if end is not None and end < ref:
        return "已结束"
    if end is None and start.date() < ref.date():
        return "已结束"
    return "进行中"


def _format(activity, now: datetime) -> str:
    parts = [f"【{activity.title}】"]
    parts.append(f"   类型：{activity.kind or '其他'}")

    if activity.start_at:
        stamp = activity.start_at.strftime("%Y-%m-%d %H:%M")
        if activity.end_at:
            stamp += f" ~ {activity.end_at.strftime('%Y-%m-%d %H:%M')}"
        parts.append(f"   时间：{stamp}（{_when_label(activity.start_at, activity.end_at, now)}）")
    else:
        parts.append("   时间：待定")

    if activity.location:
        parts.append(f"   地点：{activity.location}")
    if activity.organizer:
        parts.append(f"   主办：{activity.organizer}")
    if activity.summary:
        parts.append(f"   简介：{activity.summary[:120]}")
    if activity.registration_url:
        parts.append(f"   报名：{activity.registration_url}")
    return "\n".join(parts)


@tool
async def list_activities(when: str = "upcoming", keyword: str = "", limit: int = 5) -> str:
    """用途：查询活动中心已发布的讲座、展览、读书会、培训与竞赛。
    适用：用户询问活动中心的活动、报名方式或往期活动。
    不适用：官网新闻、通知公告与官网讲座预告用 search_latest_news。
    参数：when 取 upcoming（默认）、ongoing、past 或 all；keyword 可选筛选词；limit 最多 10。
    返回：活动标题、时间、地点、主办与报名信息（以工具返回为准）；只含已发布活动。
    边界：查不到不代表不存在（草稿尚未发布）；不要补充未发布内容或编造报名链接。
    """
    limit = max(1, min(int(limit or 5), _MAX_ROWS))
    when = (when or "upcoming").strip().lower()
    if when not in ("upcoming", "ongoing", "past", "all"):
        when = "upcoming"

    try:
        async with async_session() as session:
            items, total = await svc.list_activities(
                session,
                # 学生视角：只给已发布的。草稿是待核对内容，不能由助手念出来。
                include_unpublished=False,
                when="" if when == "all" else when,
                q=(keyword or "").strip(),
                page=1,
                size=limit,
            )
    except Exception as exc:
        logger.warning("list_activities tool failed: %s", exc)
        return f"活动查询失败：{exc}"

    if not items:
        scope = {
            "upcoming": "即将开始",
            "ongoing": "进行中",
            "past": "往期",
            "all": "",
        }[when]
        suffix = f"（关键词「{keyword}」）" if keyword else ""
        return f"目前没有{scope}的活动{suffix}。可以到「活动中心」页面查看完整列表。"

    now = now_local_naive()
    header = {
        "upcoming": "即将开始的活动",
        "ongoing": "正在进行中的活动",
        "past": "往期活动",
        "all": "活动",
    }[when]
    lines = [f"{header}（共 {total} 条，显示前 {len(items)} 条）：", ""]
    lines.extend(_format(a, now) for a in items)
    lines.append("")
    lines.append("完整信息与报名入口见「活动中心」页面。")
    return "\n".join(lines)

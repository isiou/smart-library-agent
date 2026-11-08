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
from app.tools.arguments import clamp_int, clean_text, tool_guard
from app.utils.context import current_user_id
from app.utils.datetimes import as_local_aware, now_local_naive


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
    """
    工具作用：查询活动中心已发布的讲座、展览、读书会、培训与竞赛。
    使用条件：需登录，未登录返回登录提示。读者询问活动中心的排期活动、报名方式或往期活动时调用；本工具对应活动中心的「排期活动」视图。读者笼统询问“最近有哪些活动、讲座或通知”时，先调用 `get_current_datetime`，再在同一轮同时调用本工具、`search_latest_news` 与 `list_reading_activities`。官网新闻与通知由 `search_latest_news` 负责，阅读档案由 `list_reading_activities` 负责。
    参数与可选：`when` 可取 `upcoming`、`ongoing`、`past` 或 `all`，默认 `upcoming`；`keyword` 为可选筛选词；`limit` 为返回条数，范围 1–10，默认 5。
    返回值：返回活动标题、时间、地点、主办与报名信息；只包含已发布活动。
    失败与边界：未登录时提示登录后使用（活动目录 REST 端点同样要求登录，两条入口的口径一致）。查不到不代表不存在，草稿可能尚未发布；不要补充未发布内容或编造报名链接。参数无效时说明可选值。
    """
    # 活动目录 REST 端点要求登录；工具曾经对游客放行，同一份数据两套权限。
    # 与 get_activity_detail 的未登录文案保持同一句式。
    if current_user_id.get() is None:
        return "活动目录查询需要登录后使用。"

    limit = clamp_int(limit, default=5, minimum=1, maximum=_MAX_ROWS)
    when = clean_text(when).lower() or "upcoming"
    if when not in ("upcoming", "ongoing", "past", "all"):
        return "参数错误：`when` 可取 `upcoming`、`ongoing`、`past` 或 `all`。"
    keyword = clean_text(keyword)

    try:
        async with async_session() as session:
            items, total = await svc.list_activities(
                session,
                # 学生视角：只给已发布的。草稿是待核对内容，不能由助手念出来。
                include_unpublished=False,
                when="" if when == "all" else when,
                q=keyword,
                page=1,
                size=limit,
            )
    except Exception:
        logger.exception("list_activities tool failed")
        return "活动查询暂时不可用，请稍后重试。"

    if not items:
        scope = {
            "upcoming": "即将开始",
            "ongoing": "进行中",
            "past": "往期",
            "all": "",
        }[when]
        suffix = f"（关键词“{keyword}”）" if keyword else ""
        return f"目前没有{scope}的活动{suffix}。可以到“活动中心”页面查看完整列表。"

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


def _activity_datetime(value) -> str:
    aware = as_local_aware(value)
    return aware.strftime("%Y-%m-%d %H:%M") if aware else "时间待定"


@tool
@tool_guard("活动详情查询暂时不可用，请稍后重试。")
async def get_activity_detail(activity_id: int) -> str:
    """
    工具作用：读取活动中心一条已发布活动的完整信息。
    使用条件：读者已经找到某场活动，追问详情、报名方式或具体安排时调用。只需要目录或筛选时改用 `list_activities`。
    参数与可选：`activity_id` 为必填活动编号。
    返回值：返回活动标题、类型、开始与结束时间、地点、主办、摘要、正文、报名链接与来源链接。
    失败与边界：需要登录后使用；草稿与已取消活动按不存在处理；不编造报名方式或活动时间。
    """
    if current_user_id.get() is None:
        return "活动详情查询需要登录后使用。"

    value = clamp_int(activity_id, default=0, minimum=1, maximum=2_000_000_000)
    if not value:
        return "参数错误：请提供有效的活动编号。"

    async with async_session() as session:
        activity = await svc.get_activity(session, value)
    if activity is None or activity.status != "published":
        return "未找到该活动。"

    lines = [
        f"活动：{activity.title}",
        f"类型：{activity.kind or '其他'}",
        f"时间：{_activity_datetime(activity.start_at)} 至 {_activity_datetime(activity.end_at)}",
    ]
    if activity.location:
        lines.append(f"地点：{activity.location}")
    if activity.organizer:
        lines.append(f"主办：{activity.organizer}")
    if activity.summary:
        lines.append(f"摘要：{activity.summary}")
    if activity.content:
        content = activity.content.strip()
        if len(content) > 2500:
            content = content[:2500].rstrip() + "……"
        lines.extend(["", "正文：", content])
    if activity.registration_url:
        lines.append(f"报名：{activity.registration_url}")
    if activity.source_url and str(activity.source_url).startswith(("http://", "https://")):
        lines.append(f"来源：{activity.source_url}")
    lines.append("")
    lines.append("活动时间、地点与报名要求以本详情和活动中心原文为准。")
    return "\n".join(lines)


get_activity_detail_tool = get_activity_detail

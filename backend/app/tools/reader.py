"""读者账户画像与社群工具"""

from __future__ import annotations

import logging
from datetime import date, datetime

from langchain_core.tools import tool
from sqlalchemy import func, select

from app.database.models import Book, BorrowingRecord, User
from app.database.session import async_session
from app.services import interest_graph_service as igs
from app.services import reader_profile_service as rps
from app.tools.arguments import clamp_int, tool_guard
from app.utils.context import current_user_id, current_user_role


logger = logging.getLogger(__name__)

_STATUS_LABELS = {
    "borrowed": "借阅中",
    "overdue": "已逾期",
    "returned": "已归还",
    "returned_late": "逾期归还",
}
_MAX_BORROWING_ROWS = 50
_MAX_PEERS = 10
_MAX_COMMUNITIES = 10


def _date_label(value: date | datetime | None) -> str:
    """格式化日期，缺失时显示未记录"""
    return value.strftime("%Y-%m-%d") if value else "未记录"


def _login_required(action: str) -> str:
    """生成未登录提示"""
    return f"{action}需要登录后使用。"


@tool
@tool_guard("借阅记录查询暂时不可用，请稍后重试。")
async def get_my_borrowing() -> str:
    """
    工具作用：查询当前登录读者本人的借阅记录、应还日期与借阅状态。
    使用条件：读者询问“我借了什么书”“什么时候到期”“有没有逾期”时调用。只查询当前登录账号，不接受其他读者的用户编号。
    参数与可选：无参数。
    返回值：返回借阅总数、当前在借数量，以及按借阅时间倒序排列的记录，最多 50 条。每条包含书名、作者、借阅日期、应还日期与状态。
    失败与边界：未登录时提示登录后使用；没有借阅记录时明确说明。该工具只读，不执行续借、归还或预约。
    """
    user_id = current_user_id.get()
    if user_id is None:
        return _login_required("借阅记录查询")

    async with async_session() as session:
        total = (
            await session.execute(
                select(func.count(BorrowingRecord.id)).where(
                    BorrowingRecord.user_id == user_id
                )
            )
        ).scalar() or 0
        active = (
            await session.execute(
                select(func.count(BorrowingRecord.id)).where(
                    BorrowingRecord.user_id == user_id,
                    BorrowingRecord.status.in_(("borrowed", "overdue")),
                )
            )
        ).scalar() or 0
        rows = (
            await session.execute(
                select(
                    BorrowingRecord.borrowed_at,
                    BorrowingRecord.due_date,
                    BorrowingRecord.returned_at,
                    BorrowingRecord.status,
                    Book.title,
                    Book.author,
                )
                .join(Book, BorrowingRecord.book_id == Book.id)
                .where(BorrowingRecord.user_id == user_id)
                .order_by(BorrowingRecord.borrowed_at.desc())
                .limit(_MAX_BORROWING_ROWS)
            )
        ).all()

    if not rows:
        return "当前账号没有借阅记录。"

    lines = [
        f"当前账号共有 {total} 条借阅记录，其中在借 {active} 条；以下为最近 {len(rows)} 条："
    ]
    for row in rows:
        status = _STATUS_LABELS.get(row.status, row.status or "未知")
        author = row.author or "作者未知"
        returned = (
            f"，归还日期 {_date_label(row.returned_at)}" if row.returned_at else ""
        )
        lines.append(
            f"- 《{row.title}》 {author}；借阅 {_date_label(row.borrowed_at)}；"
            f"应还 {_date_label(row.due_date)}{returned}；状态：{status}"
        )
    if active:
        lines.append("")
        lines.append(
            "请在应还日期前归还或办理续借；续借与归还操作请到借阅系统或服务台完成。"
        )
    return "\n".join(lines)


@tool
@tool_guard("阅读画像查询暂时不可用，请稍后重试。")
async def get_my_reading_profile() -> str:
    """
    工具作用：读取当前登录读者本人的确定性阅读画像。
    使用条件：读者询问“我的阅读偏好”“我的借阅习惯”“给我做一份阅读总结”时调用。画像只依据本人借阅、偏好标签与推荐反馈，不包含到馆、座位或研讨室数据。
    参数与可选：无参数。
    返回值：返回借阅总数、当前在借数量、按时归还率、偏好类目、偏好标签、最近借阅与推荐记录统计。
    失败与边界：未登录时提示登录后使用；没有借阅记录时明确说明无法生成画像；不调用大模型，不输出其他读者的数据。
    """
    user_id = current_user_id.get()
    if user_id is None:
        return _login_required("阅读画像查询")

    async with async_session() as session:
        user = await session.get(User, user_id)
        if user is None:
            return "当前账号不存在，请重新登录后再试。"
        facts = await rps.build_reader_facts(session, user)

    borrowing = facts["borrowing"]
    total = borrowing["total"]
    if not total:
        return "当前账号还没有借阅记录，暂时无法生成阅读画像。"

    categories = borrowing["by_category"][:5]
    preferences = facts["preferences"][:8]
    recent_titles = borrowing["recent_titles"][:5]
    recommendations = facts["recommendations"]

    lines = [
        "阅读画像（仅基于本人借阅、偏好与推荐反馈）：",
        f"- 借阅总数：{total}；当前在借：{borrowing['currently_borrowed']}；"
        f"按时归还率：{borrowing['on_time_rate']:.1%}",
        f"- 借阅区间：{borrowing['span_from'] or '未记录'} 至 {borrowing['span_to'] or '未记录'}",
    ]
    if categories:
        lines.append(
            "- 偏好类目："
            + "、".join(f"{row['category']}（{row['count']} 次）" for row in categories)
        )
    if preferences:
        lines.append("- 偏好标签：" + "、".join(row["tag"] for row in preferences))
    if recent_titles:
        lines.append(
            "- 最近借阅：" + "、".join(f"《{row['title']}》" for row in recent_titles)
        )
    lines.append(
        f"- 推荐记录：{recommendations['total']} 条，接受 {recommendations['accepted']} 条"
    )
    if not facts["sufficient"]:
        lines.append("- 样本提示：借阅记录较少，画像结论仅供参考。")
    lines.append(f"- 数据边界：{facts['scope_note']}")
    return "\n".join(lines)


@tool
@tool_guard("学习伙伴查询暂时不可用，请稍后重试。")
async def find_reading_peers(limit: int = 5) -> str:
    """
    工具作用：根据当前读者的兴趣画像寻找兴趣相近的学习伙伴。
    使用条件：读者明确希望找同好、学习伙伴或阅读搭子时调用。只返回当前读者可见的读者，不接受用户编号。
    参数与可选：`limit` 为返回人数，范围 1–10，默认 5。
    返回值：返回相近读者的显示名、相似度、共同兴趣，以及对方允许公开的院系与专业。
    失败与边界：未登录时提示登录后使用；没有兴趣证据时明确说明无法撮合；不返回 private 读者，不推断未公开的院系或专业。
    """
    user_id = current_user_id.get()
    if user_id is None:
        return _login_required("学习伙伴查询")

    limit = clamp_int(limit, default=5, minimum=1, maximum=_MAX_PEERS)
    async with async_session() as session:
        profiles, _communities = await igs.load_snapshot(session)

    me = next((profile for profile in profiles if profile.user_id == user_id), None)
    if me is None:
        return "尚未生成你的兴趣画像。先借阅或保存一些阅读偏好后再试。"

    matches = igs.match_peers(me, profiles, limit=limit, include_private=False)
    if not matches:
        return "暂未找到兴趣相近的读者。可以先补充阅读偏好，或稍后再试。"

    lines = ["与你兴趣相近的读者："]
    for item in matches:
        shared = "、".join(item.get("shared_interests") or []) or "暂无共同标签"
        detail = f"相似度 {round(item['similarity'] * 100)}%；共同兴趣：{shared}"
        affiliation = " / ".join(
            part for part in (item.get("department"), item.get("major")) if part
        )
        if affiliation:
            detail += f"；院系与专业：{affiliation}"
        lines.append(f"- {item['display_name']}：{detail}")
    lines.append("")
    lines.append("只展示对方允许公开的信息；如需进一步联系，请通过图书馆读者服务渠道。")
    return "\n".join(lines)


@tool
@tool_guard("学习社群查询暂时不可用，请稍后重试。")
async def list_reading_communities(limit: int = 10) -> str:
    """
    工具作用：列出当前读者可见的阅读兴趣社群与主题。
    使用条件：读者询问“有哪些读书社群”“我属于哪些社群”“想加入阅读小组”时调用。
    参数与可选：`limit` 为返回社群数，范围 1–20，默认 10。
    返回值：返回社群名称、主题、关键词、可见成员数量；只有社群成员或管理员可以看到成员名单。
    失败与边界：未登录时提示登录后使用；不展示 private 读者，不展示非成员社群的成员名单，不提供加入或退出操作。
    """
    user_id = current_user_id.get()
    if user_id is None:
        return _login_required("学习社群查询")

    limit = clamp_int(limit, default=_MAX_COMMUNITIES, minimum=1, maximum=20)

    is_admin = current_user_role.get() == "admin"
    async with async_session() as session:
        profiles, communities = await igs.load_snapshot(session)

    by_id = {profile.user_id: profile for profile in profiles}
    visible_ids = (
        None
        if is_admin
        else {
            profile.user_id
            for profile in profiles
            if profile.user_id == user_id or profile.profile_visibility != "private"
        }
    )
    if not communities:
        return "当前还没有可用的阅读社群。可以先补充阅读偏好，系统会在有足够同好时生成社群。"

    lines = ["阅读兴趣社群："]
    for community in communities[:limit]:
        payload = community.to_dict(
            by_id,
            visible_ids=visible_ids,
            viewer_id=user_id,
            include_affiliation=is_admin,
        )
        is_member = any(uid == user_id for uid, _affinity in community.members)
        keywords = "、".join(payload.get("keywords") or []) or "暂无关键词"
        lines.append(
            f"- {payload['name']}（{payload['theme']}）：关键词 {keywords}；"
            f"可见成员 {payload['member_count']} 人"
        )
        if is_member or is_admin:
            names = "、".join(
                member["display_name"] for member in payload["members"][:8]
            )
            if names:
                lines.append(f"  成员：{names}")
        elif not is_member:
            lines.append("  成员名单仅社群成员可见。")
    return "\n".join(lines)

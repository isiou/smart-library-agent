"""活动查询增删改与统计"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Activity, User
from app.services.activity.common import SOURCE_MANUAL
from app.utils.datetimes import now_local_naive
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)


def _apply_when(stmt, when: str, now: datetime):
    """按时间状态过滤活动"""
    # 缺省结束时间取开始日次日零点
    effective_end = func.coalesce(Activity.end_at, func.datetime(func.date(Activity.start_at), "+1 day"))

    if when == "upcoming":
        return stmt.where(Activity.start_at.is_not(None), Activity.start_at >= now)
    if when == "ongoing":
        return stmt.where(
            Activity.start_at.is_not(None),
            Activity.start_at <= now,
            effective_end >= now,
        )
    if when == "past":
        # 按同一有效结束时间判定已结束状态
        return stmt.where(
            Activity.start_at.is_not(None),
            effective_end < now,
        )
    return stmt


async def list_activities(
    session: AsyncSession,
    *,
    include_unpublished: bool = False,
    when: str = "",
    kind: str = "",
    q: str = "",
    page: int = 1,
    size: int = 20,
) -> tuple[list[Activity], int]:
    """分页查询活动

    Args:
        include_unpublished: 是否包含未发布活动
        when: 时间状态筛选条件
        session: 会话参数
        kind: 文本结果
        q: 文本结果
        page: 整数结果
        size: 整数结果

    Returns:
        处理结果
    """
    # 按北京时间墙钟进行时间筛选
    now = now_local_naive()
    conditions = []
    if not include_unpublished:
        # 非管理端仅返回已发布活动
        conditions.append(Activity.status == "published")
    if kind:
        conditions.append(Activity.kind == kind)
    if q:
        like = like_pattern(q)
        conditions.append(
            or_(
                Activity.title.like(like, escape="\\"),
                Activity.summary.like(like, escape="\\"),
            )
        )

    count_stmt = select(func.count(Activity.id))
    list_stmt = select(Activity)
    for cond in conditions:
        count_stmt = count_stmt.where(cond)
        list_stmt = list_stmt.where(cond)

    list_stmt = _apply_when(list_stmt, when, now)
    count_stmt = _apply_when(count_stmt, when, now)

    total = (await session.execute(count_stmt)).scalar() or 0

    # 按时间状态决定排序方向
    if when == "past":
        list_stmt = list_stmt.order_by(Activity.start_at.desc().nullslast(), Activity.id.desc())
    else:
        list_stmt = list_stmt.order_by(Activity.start_at.asc().nullslast(), Activity.id.desc())

    rows = (await session.execute(list_stmt.offset(max(page - 1, 0) * size).limit(size))).scalars().all()
    return list(rows), total


async def get_activity(session: AsyncSession, activity_id: int) -> Activity | None:
    """按编号查询单条活动

    Args:
        session: 会话参数
        activity_id: 整数结果

    Returns:
        处理结果
    """
    return (await session.execute(select(Activity).where(Activity.id == activity_id))).scalar_one_or_none()


# 写入操作


async def create_activity(session: AsyncSession, data: dict, *, user: User | None = None) -> Activity:
    """创建活动

    Args:
        session: 会话参数
        data: 字典结果
        user: 用户参数

    Returns:
        处理结果
    """
    payload = {k: v for k, v in data.items() if hasattr(Activity, k)}
    payload.setdefault("source", SOURCE_MANUAL)
    payload.setdefault("status", "published")
    if user is not None:
        payload["created_by"] = user.id
    activity = Activity(**payload)
    session.add(activity)
    await session.commit()
    await session.refresh(activity)
    return activity


async def update_activity(session: AsyncSession, activity: Activity, data: dict) -> Activity:
    """按给定数据更新活动

    Args:
        session: 会话参数
        activity: 活动参数
        data: 字典结果

    Returns:
        处理结果

    Raises:
        ValueError: 异常情形
    """
    for key, value in data.items():
        if hasattr(Activity, key):
            setattr(activity, key, value)
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        raise ValueError("end_at 不能早于 start_at（时间顺序会在筛选里自相矛盾）")
    await session.commit()
    await session.refresh(activity)
    return activity


async def delete_activity(session: AsyncSession, activity: Activity) -> None:
    """删除活动

    Args:
        session: 会话参数
        activity: 活动参数
    """
    await session.delete(activity)
    await session.commit()


async def activity_stats(session: AsyncSession) -> dict:
    """统计活动页头计数

    Args:
        session: 会话参数

    Returns:
        字典结果
    """
    now = now_local_naive()
    total = (await session.execute(select(func.count(Activity.id)))).scalar() or 0
    published = (
        await session.execute(select(func.count(Activity.id)).where(Activity.status == "published"))
    ).scalar() or 0
    upcoming = (
        await session.execute(
            select(func.count(Activity.id)).where(
                Activity.status == "published",
                Activity.start_at.is_not(None),
                Activity.start_at >= now,
            )
        )
    ).scalar() or 0
    drafts = (
        await session.execute(select(func.count(Activity.id)).where(Activity.status == "draft"))
    ).scalar() or 0
    by_source = (
        await session.execute(select(Activity.source, func.count(Activity.id)).group_by(Activity.source))
    ).all()
    return {
        "total": total,
        "published": published,
        "upcoming": upcoming,
        "drafts": drafts,
        "by_source": [{"source": s or "manual", "count": n} for s, n in by_source],
    }

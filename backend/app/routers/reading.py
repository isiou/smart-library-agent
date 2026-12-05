"""官网阅读活动档案公开读取端点"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ONLINE_DATA_ENABLED
from app.database.models import ReadingArticle
from app.database.session import get_session
from app.schemas.reading import ReadingArticleOut, ReadingListOut, ReadingProjectOut
from app.services.official_content_service import READING_PROJECTS
from app.utils import rate_limit
from app.utils.pagination import page_window
from app.utils.sql import escape_like


router = APIRouter(prefix="/api/v1/reading-activities", tags=["reading-activities"])


@router.get("", response_model=ReadingListOut)
async def list_reading_activities(
    request: Request,
    project: str = Query(default="", description="专题 key"),
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
):
    """分页查询阅读活动档案，在线数据关闭时返回空列表

    Args:
        project: 项目标识
        q: 检索词
        page: 页码，从 1 开始
        size: 每页条数
        request: 请求参数
        session: 会话参数

    Returns:
        处理结果
    """
    if not ONLINE_DATA_ENABLED:
        return ReadingListOut(enabled=False, items=[], total=0, page=page, size=size, projects=[])

    rate_limit.check(request, None, limit=rate_limit.READ_LIMIT, scope="reading_activities")
    offset, limit = page_window(page, size)

    stmt = select(ReadingArticle)
    count_stmt = select(func.count()).select_from(ReadingArticle)
    if project:
        stmt = stmt.where(ReadingArticle.project_key == project)
        count_stmt = count_stmt.where(ReadingArticle.project_key == project)
    if q.strip():
        term = f"%{escape_like(q.strip()[:100])}%"
        where = or_(
            ReadingArticle.title.ilike(term, escape="\\"),
            ReadingArticle.summary.ilike(term, escape="\\"),
        )
        stmt = stmt.where(where)
        count_stmt = count_stmt.where(where)

    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(
                    ReadingArticle.published_at.desc(),
                    ReadingArticle.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    counts = dict(
        (
            await session.execute(
                select(ReadingArticle.project_key, func.count(ReadingArticle.id)).group_by(
                    ReadingArticle.project_key
                )
            )
        ).all()
    )
    projects = [
        ReadingProjectOut(key=key, label=label, count=counts.get(key, 0))
        for key, label in READING_PROJECTS
        if counts.get(key, 0)
    ]
    return ReadingListOut(
        enabled=True,
        items=[ReadingArticleOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        size=size,
        projects=projects,
    )

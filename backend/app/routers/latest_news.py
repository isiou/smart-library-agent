"""最新消息端点：官网栏目消息的公开读取、管理员审核与手动同步。"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import LatestNews, LatestNewsSyncRun
from app.database.session import async_session, get_session
from app.schemas.latest_news import (
    LatestNewsListOut,
    LatestNewsOut,
    LatestNewsStatsOut,
    LatestNewsSummaryOut,
    LatestNewsSyncOut,
    LatestNewsUpdate,
)
from app.services import latest_news_service as svc
from app.utils.auth import get_optional_user, require_admin


router = APIRouter(prefix="/api/v1/latest-news", tags=["latest-news"])


def _admin(user) -> bool:
    return getattr(user, "role", "") == "admin"


@router.get("", response_model=LatestNewsListOut)
async def get_news(
    category: str = Query("", pattern="^(|latest|notice|lecture)$"),
    q: str = Query("", max_length=100),
    include_unpublished: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    status = "" if include_unpublished and _admin(current_user) else "published"
    items, total = await svc.list_news(session, category=category, q=q, status=status, page=page, size=size)
    output = [LatestNewsSummaryOut.model_validate(item) for item in items]
    if not _admin(current_user):
        output = [item.model_copy(update={"review_reason": None, "reviewed_at": None}) for item in output]
    return LatestNewsListOut(items=output, total=total, page=page, size=size)


@router.get("/admin/status", response_model=LatestNewsStatsOut)
async def get_admin_status(_admin_user=Depends(require_admin), session: AsyncSession = Depends(get_session)):
    counts = {}
    for status in ("published", "pending", "withdrawn", "rejected"):
        counts[status] = int(
            (
                await session.scalar(
                    select(func.count()).select_from(LatestNews).where(LatestNews.status == status)
                )
            )
            or 0
        )
    total = sum(counts.values())
    last = await session.scalar(select(LatestNewsSyncRun).order_by(LatestNewsSyncRun.id.desc()).limit(1))
    # `last` 是 ORM 对象，交给 pydantic 自己接（`LatestNewsSyncOut` 开了 from_attributes）。
    # 早先这里写的是 `LatestNewsSyncOut.model_validate(last).model_dump()`，而那个模型
    # 漏了 `from_attributes`，于是这个接口直接 500 —— 列表接口却一切正常。
    return LatestNewsStatsOut(total=total, **counts, last_sync=last)


@router.post("/sync", response_model=LatestNewsSyncOut)
async def manual_sync(_admin_user=Depends(require_admin)):
    try:
        run = await svc.sync_news(async_session, trigger="manual")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return LatestNewsSyncOut.model_validate(run)


@router.get("/{news_id}", response_model=LatestNewsOut)
async def get_news_item(
    news_id: int, session: AsyncSession = Depends(get_session), current_user=Depends(get_optional_user)
):
    item = await session.get(LatestNews, news_id)
    if item is None or (item.status != "published" and not _admin(current_user)):
        raise HTTPException(status_code=404, detail="消息不存在")
    result = LatestNewsOut.model_validate(item)
    if not _admin(current_user):
        result = result.model_copy(update={"review_reason": None, "reviewed_at": None})
    return result


@router.put("/{news_id}", response_model=LatestNewsOut)
async def update_news(
    news_id: int,
    body: LatestNewsUpdate,
    _admin_user=Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    item = await session.get(LatestNews, news_id)
    if item is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    values = body.model_dump(exclude_unset=True)
    # 管理员改的是纯文本正文；旧的结构化 HTML 已经和它不一致，必须作废，
    # 详情页会退回纯文本而不是继续显示旧表格/图片。
    if "content" in values:
        values["content_html"] = None
    if "source_url" in values:
        parsed = urlparse(str(values["source_url"]))
        if (
            parsed.scheme != "https"
            or parsed.hostname != "library.xujc.com"
            or not parsed.path.endswith("/page.htm")
        ):
            raise HTTPException(status_code=422, detail="来源链接必须是图书馆官网文章页")
        values["source_url"] = str(values["source_url"])
        duplicate = await session.scalar(
            select(LatestNews.id).where(
                LatestNews.source_url == values["source_url"], LatestNews.id != item.id
            )
        )
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="该官网文章已存在")
    if values.get("status") == "published":
        item.reviewed_at = datetime.now()
        item.review_reason = "管理员审核发布"
    for key, value in values.items():
        setattr(item, key, value)
    item.updated_at = datetime.now()
    await session.commit()
    await session.refresh(item)
    return LatestNewsOut.model_validate(item)

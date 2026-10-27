"""最新消息端点：官网栏目消息的公开读取、管理员审核与手动同步。"""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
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
from app.utils import rate_limit
from app.utils.auth import get_optional_user, is_admin, require_admin
from app.utils.datetimes import now_local_naive


router = APIRouter(prefix="/api/v1/latest-news", tags=["latest-news"])


def _resolve_status(admin: bool, requested: str, include_unpublished: bool) -> str:
    """决定列表查询的 status 条件。

    非管理员永远只看已发布：`status` 与 `include_unpublished` 都是查询参数，
    不能成为绕过发布流程的入口。管理员显式指定状态时按状态筛选；否则
    `include_unpublished=true` 返回全部状态，默认仍是已发布。
    """
    if not admin:
        return "published"
    if requested:
        return requested
    return "" if include_unpublished else "published"


@router.get("", response_model=LatestNewsListOut)
async def get_news(
    request: Request,
    category: str = Query("", pattern="^(|latest|notice|lecture)$"),
    q: str = Query("", max_length=100),
    status: str = Query("", pattern="^(|published|pending|withdrawn|rejected)$"),
    include_unpublished: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="latest_news_read")
    resolved_status = _resolve_status(is_admin(current_user), status, include_unpublished)
    items, total = await svc.list_news(
        session, category=category, q=q, status=resolved_status, page=page, size=size
    )
    output = [LatestNewsSummaryOut.model_validate(item) for item in items]
    if not is_admin(current_user):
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
    # 回归绊线：该模型必须保留 `from_attributes`，否则这个端点直接 500，
    # 而列表端点却一切正常。
    return LatestNewsStatsOut(total=total, **counts, last_sync=last)


@router.post("/sync", response_model=LatestNewsSyncOut)
async def manual_sync(request: Request, _admin_user=Depends(require_admin)):
    rate_limit.check(request, _admin_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        run = await svc.sync_news(async_session, trigger="manual")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return LatestNewsSyncOut.model_validate(run)


@router.get("/{news_id}", response_model=LatestNewsOut)
async def get_news_item(
    news_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    item = await session.get(LatestNews, news_id)
    if item is None or (item.status != "published" and not is_admin(current_user)):
        raise HTTPException(status_code=404, detail="消息不存在")
    result = LatestNewsOut.model_validate(item)
    if not is_admin(current_user):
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
        item.reviewed_at = now_local_naive()
        item.review_reason = "管理员审核发布"
    for key, value in values.items():
        setattr(item, key, value)
    item.updated_at = now_local_naive()
    await session.commit()
    await session.refresh(item)
    return LatestNewsOut.model_validate(item)

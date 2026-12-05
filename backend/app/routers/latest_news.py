"""最新消息公开读取、管理员审核与手动同步端点"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ONLINE_DATA_ENABLED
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
from app.schemas.tasks import TaskAcceptedOut
from app.services import latest_news_service as svc
from app.services import task_service
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import get_optional_user, is_admin, require_admin
from app.utils.datetimes import now_local_naive


router = APIRouter(prefix="/api/v1/latest-news", tags=["latest-news"])


def _resolve_status(admin: bool, requested: str, include_unpublished: bool) -> str:
    """解析列表查询的状态过滤条件，非管理员仅见已发布"""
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
    """分页查询最新消息，非管理员仅见已发布条目

    Args:
        category: 分类名
        q: 检索词
        status: 状态值
        include_unpublished: 是否包含未发布条目
        page: 页码，从 1 开始
        size: 每页条数
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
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
    """查询各状态消息计数与最近一次同步记录

    Args:
        _admin_user: 参数值
        session: 会话参数

    Returns:
        处理结果
    """
    status_rows = (
        await session.execute(select(LatestNews.status, func.count()).group_by(LatestNews.status))
    ).all()
    status_counts = {status: int(n or 0) for status, n in status_rows}
    counts = {
        status: status_counts.get(status, 0) for status in ("published", "pending", "withdrawn", "rejected")
    }
    total = sum(counts.values())
    last = await session.scalar(select(LatestNewsSyncRun).order_by(LatestNewsSyncRun.id.desc()).limit(1))
    return LatestNewsStatsOut(total=total, **counts, last_sync=last)


_KEY_LATEST_NEWS_SYNC = "latest_news_sync"


async def _run_latest_news_sync(task_id: str) -> dict:
    """后台执行官网栏目抓取与 AI 审核同步"""
    run = await svc.sync_news(async_session, trigger="manual")
    # 经 LatestNewsSyncOut 归一计数以保证结果可 JSON 序列化
    return LatestNewsSyncOut.model_validate(run).model_dump(mode="json")


@router.post("/sync", response_model=TaskAcceptedOut, status_code=202)
async def manual_sync(
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin_user=Depends(require_admin),
):
    """后台手动同步官网栏目并立即返回 202

    Args:
        request: 请求参数
        session: 会话参数
        _admin_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _admin_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    if not ONLINE_DATA_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="在线数据模式已关闭，无法手动同步最新消息；可在配置中将 ONLINE_DATA_MODE 设为 on 后重试",
        )
    stale_before = now_local_naive() - timedelta(hours=6)
    running = await session.scalar(
        select(LatestNewsSyncRun.id).where(
            LatestNewsSyncRun.status == "running",
            LatestNewsSyncRun.started_at >= stale_before,
        )
    )
    if running is not None:
        raise HTTPException(status_code=409, detail="最新消息同步正在进行，请稍后再试")
    try:
        record = task_service.start_task("同步最新消息", _KEY_LATEST_NEWS_SYNC, _run_latest_news_sync)
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


@router.get("/{news_id}", response_model=LatestNewsOut)
async def get_news_item(
    news_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """获取消息详情，未发布消息对非管理员返回 404

    Args:
        news_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
    request: Request,
    _admin_user=Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    """更新消息并记录审计

    Args:
        news_id: 消息 ID
        body: 请求体
        _admin_user: 管理员身份，仅用于权限校验
        request: 请求参数
        session: 会话参数

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = await session.get(LatestNews, news_id)
    if item is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    values = body.model_dump(exclude_unset=True)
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
    # 审计仅记录动作与主键，不记录标题、正文与审核理由
    action = {
        "published": "latest_news_publish",
        "withdrawn": "latest_news_withdraw",
    }.get(values.get("status"), "latest_news_update")
    audit(action, actor_id=_admin_user.id, target=item.id, request=request)
    return LatestNewsOut.model_validate(item)

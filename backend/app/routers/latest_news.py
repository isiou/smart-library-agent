"""最新消息端点：官网栏目消息的公开读取、管理员审核与手动同步。"""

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
    # 一次聚合替代按状态各发一次 COUNT：同一张表扫四遍换一遍 GROUP BY。
    # 语义与响应字段完全不变——total 仍只由这四个已知状态求和，status 为 NULL
    # 或出现未知取值的行不计入（与原实现逐状态 WHERE 的行为一致）。
    status_rows = (
        await session.execute(select(LatestNews.status, func.count()).group_by(LatestNews.status))
    ).all()
    status_counts = {status: int(n or 0) for status, n in status_rows}
    counts = {
        status: status_counts.get(status, 0) for status in ("published", "pending", "withdrawn", "rejected")
    }
    total = sum(counts.values())
    last = await session.scalar(select(LatestNewsSyncRun).order_by(LatestNewsSyncRun.id.desc()).limit(1))
    # `last` 是 ORM 对象，交给 pydantic 自己接（`LatestNewsSyncOut` 开了 from_attributes）。
    # 回归绊线：该模型必须保留 `from_attributes`，否则这个端点直接 500，
    # 而列表端点却一切正常。
    return LatestNewsStatsOut(total=total, **counts, last_sync=last)


# 手动同步的后台任务 key，风格对齐任务注册表里其他 key。
# 同步管理面板的触发（`/admin/sync/latest_news/run`）走 sync_admin_service、
# 以运行记录判重；两条路径最终在 `latest_news_service._sync_lock` 汇合，
# 极端并发下后到的一方拿到一条失败的任务记录，而不是静默双跑。
_KEY_LATEST_NEWS_SYNC = "latest_news_sync"


async def _run_latest_news_sync(task_id: str) -> dict:
    """手动同步的后台执行：整轮要抓官网三个栏目并做 AI 审核，不能占着请求线程。"""
    run = await svc.sync_news(async_session, trigger="manual")
    # 结果必须可 JSON 序列化；计数经 LatestNewsSyncOut 归一（NULL → 0）。
    return LatestNewsSyncOut.model_validate(run).model_dump(mode="json")


@router.post("/sync", response_model=TaskAcceptedOut, status_code=202)
async def manual_sync(
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin_user=Depends(require_admin),
):
    """手动同步官网三个栏目；改为后台任务执行并立即返回 202。

    抓取要访问多个外部页面，整轮数秒到数十秒，所以端点只受理、不等待：
    新增/发布/待审等计数按 `task_id` 轮询 `GET /api/v1/admin/tasks/{task_id}`，
    也可以看 `GET /admin/status` 的 `last_sync`。
    """
    rate_limit.check(request, _admin_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    # 手动同步会真实抓官网并做 AI 审核；off 模式下定时同步已被配置层整体关闭，
    # 受理只会得到一次注定失败的任务。与同步面板 trigger_task 的闸同语义，
    # 不让 off 环境静默联网（AGENTS §2 在线数据总开关）。
    if not ONLINE_DATA_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="在线数据模式已关闭，无法手动同步最新消息；可在配置中将 ONLINE_DATA_MODE 设为 on 后重试",
        )
    # 定时同步或同步面板正在跑时直接 409，而不是受理一个注定失败的任务；
    # 与 sync_admin_service._is_running 同款 6 小时陈旧豁免 —— 进程重启遗留的
    # running 记录由 mark_interrupted_runs 收尾，不会永远挡住手动触发。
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
    # 审计只记动作与主键；标题、正文与审核理由不进日志，需要时查库。
    action = {"published": "latest_news_publish", "withdrawn": "latest_news_withdraw"}.get(
        values.get("status"), "latest_news_update"
    )
    audit(action, actor_id=_admin_user.id, target=item.id, request=request)
    return LatestNewsOut.model_validate(item)

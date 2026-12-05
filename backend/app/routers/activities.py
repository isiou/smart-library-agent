"""活动中心端点，读取需登录且写入限管理员"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import async_session, get_session
from app.schemas.activity import (
    ActivityCreate,
    ActivityListOut,
    ActivityOut,
    ActivityUpdate,
    ImportUrlsOut,
    ImportUrlsRequest,
    RefineOut,
    RefineRequest,
    SyncRequest,
    WechatStatusOut,
)
from app.schemas.tasks import TaskAcceptedOut, TaskConflictOut
from app.services import activity_service as svc
from app.services import task_service, wechat
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import get_current_user, is_admin, require_admin
from app.utils.datetimes import as_local_aware


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/activities", tags=["activities"])


def _activity_out(activity, *, include_admin: bool) -> ActivityOut:
    """构造活动响应并对非管理员隐藏 AI 整理字段"""
    out = ActivityOut.model_validate(activity)
    # 按北京时间语义统一附加 +08:00 时区
    out.start_at = as_local_aware(out.start_at)
    out.end_at = as_local_aware(out.end_at)
    out.created_at = as_local_aware(out.created_at)
    out.updated_at = as_local_aware(out.updated_at)
    out.refined_at = as_local_aware(out.refined_at)
    if not include_admin:
        out.refine_notes = None
        out.refine_provider = None
        out.field_evidence = None
        out.field_verified = None
        out.field_confidence = None
    return out


@router.get("", response_model=ActivityListOut)
async def list_activities(
    when: str = Query("", description="upcoming / ongoing / past，留空为全部"),
    kind: str = Query("", description="讲座 / 展览 / 读书会 / 培训 / 竞赛 / 其他"),
    q: str = Query("", max_length=100, description="按标题或摘要搜索"),
    include_unpublished: bool = Query(False, description="仅管理员生效"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """分页列出活动，默认仅返回已发布项

    Args:
        when: 时间范围
        kind: 类别
        q: 检索词
        include_unpublished: 是否包含未发布条目
        page: 页码，从 1 开始
        size: 每页条数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
    admin = is_admin(current_user)
    items, total = await svc.list_activities(
        session,
        # 拒绝非管理员通过参数绕过发布流程
        include_unpublished=include_unpublished and admin,
        when=when,
        kind=kind,
        q=q,
        page=page,
        size=size,
    )
    stats = await svc.activity_stats(session) if admin else {}
    return ActivityListOut(
        items=[_activity_out(a, include_admin=admin) for a in items],
        total=total,
        page=page,
        size=size,
        stats=stats,
    )


@router.get("/wechat-status", response_model=WechatStatusOut)
async def wechat_status(_admin=Depends(require_admin)):
    """返回公众号同步配置状态

    Args:
        _admin: 参数值

    Returns:
        处理结果
    """
    return WechatStatusOut(**wechat.provider_status())


@router.get("/{activity_id}", response_model=ActivityOut)
async def get_activity(
    activity_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """获取活动详情，未发布活动对非管理员返回 404

    Args:
        activity_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    if activity.status != "published" and not is_admin(current_user):
        raise HTTPException(status_code=404, detail="活动不存在")
    return _activity_out(activity, include_admin=is_admin(current_user))


@router.post("", response_model=ActivityOut, status_code=201)
async def create_activity(
    body: ActivityCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """手动录入活动并默认直接发布

    Args:
        body: 参数值
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
    activity = await svc.create_activity(session, body.model_dump(), user=current_user)
    audit("activity_create", actor_id=current_user.id, target=activity.id, request=request)
    return _activity_out(activity, include_admin=True)


@router.put("/{activity_id}", response_model=ActivityOut)
async def update_activity(
    activity_id: int,
    body: ActivityUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """更新活动字段，显式 null 表示清空

    Args:
        activity_id: 整数结果
        body: 参数值
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    try:
        data = body.model_dump(exclude_unset=True)
        for key in ("title", "status", "kind", "all_day"):
            if data.get(key) is None:
                data.pop(key, None)
        activity = await svc.update_activity(session, activity, data)
    except ValueError as exc:
        # 时间顺序校验仅在服务层可见，此处统一转为 422
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit("activity_update", actor_id=current_user.id, target=activity.id, request=request)
    return _activity_out(activity, include_admin=True)


@router.delete("/{activity_id}", status_code=200)
async def delete_activity(
    activity_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """删除指定活动

    Args:
        activity_id: 整数结果
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    await svc.delete_activity(session, activity)
    audit("activity_delete", actor_id=current_user.id, target=activity_id, request=request)
    return {"deleted": activity_id}


async def _run_activity_import_task(
    task_id: str,
    urls: list[str],
    kind: str,
    refine: bool,
    refine_provider: str,
    user_id: int | None,
) -> dict:
    """后台抓取链接正文并导入草稿，按需排队 AI 整理"""
    async with async_session() as session:
        user = await session.get(User, user_id) if user_id else None
        result = await svc.import_from_urls(session, urls, user=user, kind=kind)
        task_service.update_progress(task_id, 80)
        ids = [item["id"] for item in result["imported"]]
        if ids and refine:
            # AI 整理为独立后台任务，导入不等待其完成
            await svc.schedule_refinement(ids, provider=refine_provider)
        return result


@router.post(
    "/import-urls",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def import_urls(
    request: Request,
    body: ImportUrlsRequest,
    current_user=Depends(require_admin),
):
    """后台批量导入公众号链接并立即返回 202

    Args:
        request: 请求参数
        body: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if not body.urls:
        raise HTTPException(status_code=422, detail="请至少提供一个链接")
    if body.refine:
        rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    # 后台任务不可访问请求 session 中的 ORM 对象，先取出主键
    user_id = current_user.id
    try:
        record = task_service.start_task(
            "导入活动链接",
            task_service.KEY_ACTIVITY_IMPORT,
            lambda task_id: _run_activity_import_task(
                task_id,
                list(body.urls),
                body.kind,
                body.refine,
                body.refine_provider,
                user_id,
            ),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


@router.post("/sync-wechat", response_model=ImportUrlsOut)
async def sync_wechat(
    request: Request,
    body: SyncRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """通过微信公众号 API 批量同步活动

    Args:
        request: 请求参数
        body: 参数值
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if body.refine:
        rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        result = await svc.sync_from_wechat(session, body.account, limit=body.limit, user=current_user)
    except wechat.WechatProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("wechat sync failed")
        raise HTTPException(status_code=502, detail="公众号同步失败，请检查服务配置或稍后重试") from exc
    ids = [item["id"] for item in result["imported"]]
    audit(
        "activity_sync_wechat",
        actor_id=current_user.id,
        target=len(ids),
        request=request,
    )
    if ids and body.refine:
        await svc.schedule_refinement(ids, provider=body.refine_provider)
    return ImportUrlsOut(**result)


async def _run_activity_refine_task(task_id: str, ids: list[int], limit: int, provider: str) -> dict:
    """批量 AI 整理活动，单条失败不影响其余"""

    def progress(done: int, total: int, _activity_id: int) -> None:
        """progress信息

        Args:
            done: 整数结果
            total: 整数结果
            _activity_id: 整数结果
        """
        task_service.update_progress(task_id, int(done * 100 / total) if total else 100)

    if ids:
        return await svc.refine_many(async_session, ids, provider=provider, progress=progress)
    return await svc.refine_pending(async_session, limit=limit, provider=provider, progress=progress)


@router.post(
    "/refine-batch",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def refine_batch(
    request: Request,
    body: RefineRequest,
    current_user=Depends(require_admin),
):
    """批量 AI 整理活动，未指定 ids 时整理全部待整理项

    Args:
        request: 请求参数
        body: 参数值
        current_user: 参数值

    Returns:
        处理结果
    """
    rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        record = task_service.start_task(
            "批量整理活动",
            task_service.KEY_ACTIVITY_REFINE,
            lambda task_id: _run_activity_refine_task(task_id, list(body.ids), body.limit, body.provider),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


@router.post("/{activity_id}/refine", response_model=RefineOut)
async def refine_one(
    request: Request,
    activity_id: int,
    provider: str = Query("", description="留空则用服务端 REFINE_PROVIDER"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """AI 整理单条活动，字段无出处时降级为草稿

    Args:
        request: 请求参数
        activity_id: 整数结果
        provider: 文本结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    result = await svc.refine_activity(session, activity, provider=provider)
    return RefineOut(
        done=1 if result.get("status") == "done" else 0,
        failed=0 if result.get("status") == "done" else 1,
        skipped=0,
        total=1,
        unverified_fields=result.get("unverified") or [],
        changed=result.get("changed") or [],
        status=result.get("status", ""),
        reason=result.get("reason", ""),
    )

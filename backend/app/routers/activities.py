"""活动中心 API。

权限模型：学生只读，管理员可写。

* 读取用 `get_current_user`（需登录）—— 活动面向校内，与图书、规章一致；
* 写入用 `require_admin`。

有一处刻意的不对称：`include_unpublished` 只对管理员生效。
学生传这个参数不会看到草稿 —— 否则一个查询参数就能绕过发布流程，
把未核对的活动（时间地点是正则抽的，可能抽错）直接暴露出去。
"""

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
    """活动响应；非管理员去掉 AI 整理的内部字段。

    `refine_notes` 可能写着上游供应商异常，`field_*` 是 AI 抽取的过程数据。
    前端虽然对非管理员隐藏了它们，但直接调 API 的客户端会照样收到。
    """
    out = ActivityOut.model_validate(activity)
    # 全系统时间现在都以北京时间为准，活动时间与元数据统一附加 +08:00。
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
    """活动目录。默认只返回已发布的活动，按时间排序。"""
    admin = is_admin(current_user)
    items, total = await svc.list_activities(
        session,
        # 非管理员传 include_unpublished 也不生效 —— 参数不能成为绕过发布流程的入口。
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
    """公众号同步的配置状态。管理员据此知道该配什么，或改用批量粘贴。"""
    return WechatStatusOut(**wechat.provider_status())


@router.get("/{activity_id}", response_model=ActivityOut)
async def get_activity(
    activity_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    # 草稿与已取消的活动对学生表现为「不存在」，而不是 403 ——
    # 403 会泄露「这里有一个你无权看的东西」。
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
    """手动录入活动。手动录入默认直接发布（内容是人写的，不存在抽取错误）。"""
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
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    try:
        # 显式 null 表示「清空该字段」（时间、地点等）；必填字段不接受 null，
        # 否则会把 NOT NULL 列写成 NULL 并在提交时变成 500。
        data = body.model_dump(exclude_unset=True)
        for key in ("title", "status", "kind", "all_day"):
            if data.get(key) is None:
                data.pop(key, None)
        activity = await svc.update_activity(session, activity, data)
    except ValueError as exc:
        # 时间顺序只有服务层看得见（要与库里已有的另一端比较），所以在这里转成 422。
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
    """批量粘贴导入的后台执行：抓正文、入草稿，再按需排队 AI 整理。"""
    async with async_session() as session:
        # 请求 session 在响应发出后就关闭了，后台任务必须重新取用户行，
        # 不能把请求里那个 ORM 对象带进来（属性一旦过期就 DetachedInstanceError）。
        user = await session.get(User, user_id) if user_id else None
        result = await svc.import_from_urls(session, urls, user=user, kind=kind)
        task_service.update_progress(task_id, 80)
        ids = [item["id"] for item in result["imported"]]
        if ids and refine:
            # AI 整理本身仍是独立后台任务（一条 8–20 秒），导入不等它。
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
    """批量粘贴公众号链接导入。

    不需要任何凭据 —— 这是默认的同步路径。已导入过的链接会被跳过，
    所以重复粘贴同一批不会产生重复活动。抽不到时间/地点的会在任务的
    `needs_review` 里列出。

    一批最多 50 条链接（与 `ImportUrlsRequest.urls` 的上限一致），每条都要抓正文，
    改由后台任务执行并立即返回 202。
    """
    if not body.urls:
        raise HTTPException(status_code=422, detail="请至少提供一个链接")
    if body.refine:
        rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    # 先取出主键：请求 session 在响应后关闭，后台任务里不能再碰请求的 ORM 对象。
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
    """走微信公众号 API 批量同步。

    未配置凭据时返回 503 加可操作的提示（去配凭据，或用批量粘贴），
    而不是一个语焉不详的 500。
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
    # SE-01：批量同步会改变面向学生的活动目录，成功路径记一条审计；
    # 只记导入条数，不记公众号文章标题、链接或正文。
    audit("activity_sync_wechat", actor_id=current_user.id, target=len(ids), request=request)
    if ids and body.refine:
        await svc.schedule_refinement(ids, provider=body.refine_provider)
    return ImportUrlsOut(**result)


async def _run_activity_refine_task(task_id: str, ids: list[int], limit: int, provider: str) -> dict:
    """批量 AI 整理；每条独立 session，一条失败不影响其余。"""

    def progress(done: int, total: int, _activity_id: int) -> None:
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
    """批量 AI 整理。不传 ids 时整理所有待整理的（pending / failed）。

    这是显式 POST：会真实调用 LLM，按条数计费，不能随页面加载自动触发。
    一张活动 8–20 秒，批量整理往往是几分钟，所以改为后台任务并返回 202；
    成功/失败条数与“哪些字段追溯不到出处”都在任务结果里。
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
    """AI 整理单条活动：重排正文 + 抽取时间/地点/主办 + 回填校验依据。

    抽出的字段若追溯不到原文出处，活动会被自动降级为草稿 ——
    一个编造的时间不能未经人工核对就展示给学生。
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

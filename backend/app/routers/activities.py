"""活动中心 API。

权限模型：**学生只读，管理员可写**。

* 读取用 `get_current_user`（需登录）—— 活动面向校内，与图书、规章一致；
* 写入用 `require_admin`。

有一处刻意的不对称：**`include_unpublished` 只对管理员生效**。
学生传这个参数不会看到草稿 —— 否则一个查询参数就能绕过发布流程，
把未核对的活动（时间地点是正则抽的，可能抽错）直接暴露出去。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.services import activity_service as svc
from app.services import wechat
from app.utils.auth import get_current_user, require_admin


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/activities", tags=["activities"])


def _is_admin(user) -> bool:
    return getattr(user, "role", "") == "admin"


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
    admin = _is_admin(current_user)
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
        items=[ActivityOut.model_validate(a) for a in items],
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
    if activity.status != "published" and not _is_admin(current_user):
        raise HTTPException(status_code=404, detail="活动不存在")
    return ActivityOut.model_validate(activity)


@router.post("", response_model=ActivityOut, status_code=201)
async def create_activity(
    body: ActivityCreate,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """手动录入活动。手动录入默认直接发布（内容是人写的，不存在抽取错误）。"""
    activity = await svc.create_activity(session, body.model_dump(), user=current_user)
    return ActivityOut.model_validate(activity)


@router.put("/{activity_id}", response_model=ActivityOut)
async def update_activity(
    activity_id: int,
    body: ActivityUpdate,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    try:
        activity = await svc.update_activity(
            session, activity, body.model_dump(exclude_unset=True, exclude_none=True)
        )
    except ValueError as exc:
        # 时间顺序只有服务层看得见（要与库里已有的另一端比较），所以在这里转成 422。
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ActivityOut.model_validate(activity)


@router.delete("/{activity_id}", status_code=200)
async def delete_activity(
    activity_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    activity = await svc.get_activity(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    await svc.delete_activity(session, activity)
    return {"deleted": activity_id}


@router.post("/import-urls", response_model=ImportUrlsOut)
async def import_urls(
    body: ImportUrlsRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """批量粘贴公众号链接导入。

    **不需要任何凭据** —— 这是默认的同步路径。已导入过的链接会被跳过，
    所以重复粘贴同一批不会产生重复活动。抽不到时间/地点的会在 `needs_review` 里列出。
    """
    if not body.urls:
        raise HTTPException(status_code=422, detail="请至少提供一个链接")
    result = await svc.import_from_urls(session, body.urls, user=current_user, kind=body.kind)
    # 导入是快的（只抓正文）；AI 整理慢，放后台跑，请求立刻返回。
    ids = [item["id"] for item in result["imported"]]
    if ids and body.refine:
        await svc.schedule_refinement(ids, provider=body.refine_provider)
    return ImportUrlsOut(**result)


@router.post("/sync-wechat", response_model=ImportUrlsOut)
async def sync_wechat(
    body: SyncRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """走微信公众号 API 批量同步。

    未配置凭据时返回 **503 + 可操作的提示**（去配凭据，或用批量粘贴），
    而不是一个语焉不详的 500。
    """
    try:
        result = await svc.sync_from_wechat(session, body.account, limit=body.limit, user=current_user)
    except wechat.WechatProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("wechat sync failed")
        raise HTTPException(status_code=502, detail="公众号同步失败，请检查服务配置或稍后重试") from exc
    ids = [item["id"] for item in result["imported"]]
    if ids and body.refine:
        await svc.schedule_refinement(ids, provider=body.refine_provider)
    return ImportUrlsOut(**result)


@router.post("/refine-batch", response_model=RefineOut)
async def refine_batch(
    body: RefineRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """批量 AI 整理。不传 ids 时整理所有待整理的（pending / failed）。

    这是**显式 POST**：会真实调用 LLM，按条数计费，不能随页面加载自动触发。
    """
    if body.ids:
        result = await svc.refine_many(async_session, body.ids, provider=body.provider)
    else:
        result = await svc.refine_pending(async_session, limit=body.limit, provider=body.provider)
    return RefineOut(**result)


@router.post("/{activity_id}/refine", response_model=RefineOut)
async def refine_one(
    activity_id: int,
    provider: str = Query("", description="留空则用服务端 REFINE_PROVIDER"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_admin),
):
    """AI 整理单条活动：重排正文 + 抽取时间/地点/主办 + 回填校验依据。

    抽出的字段若**追溯不到原文出处**，活动会被自动降级为草稿 ——
    一个编造的时间不能未经人工核对就展示给学生。
    """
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

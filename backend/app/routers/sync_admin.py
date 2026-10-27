"""同步管理端：查看状态、修改落库配置并触发同步任务。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.schemas.sync import (
    SyncDashboardOut,
    SyncSettingsUpdate,
    SyncTriggerOut,
)
from app.services import sync_admin_service
from app.utils import rate_limit
from app.utils.auth import require_admin


router = APIRouter(prefix="/api/v1/admin/sync", tags=["sync-admin"])


@router.get("", response_model=SyncDashboardOut)
async def get_sync_dashboard(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """同步任务配置、最近运行、内容规模与公众号状态。"""
    return await sync_admin_service.dashboard(session)


@router.put("/settings", response_model=SyncDashboardOut)
async def update_sync_settings(
    body: SyncSettingsUpdate,
    session: AsyncSession = Depends(get_session),
    admin=Depends(require_admin),
):
    """写入同步配置；保存后下一轮循环或进程重启生效。"""
    try:
        await sync_admin_service.save_settings(
            session,
            [item.model_dump() for item in body.tasks],
            admin.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await sync_admin_service.dashboard(session)


@router.post("/{task}/run", response_model=SyncTriggerOut, status_code=202)
async def trigger_sync(
    task: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    admin=Depends(require_admin),
):
    """在后台触发一次同步；立即返回，进度由仪表盘轮询运行记录。"""
    rate_limit.check(request, admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        return await sync_admin_service.trigger_task(session, task, user_id=admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (sync_admin_service.SyncDisabledError, sync_admin_service.SyncBusyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

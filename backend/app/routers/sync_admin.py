"""同步管理端状态查询、配置修改与任务触发端点"""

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
    """返回同步配置、最近运行记录与内容规模

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    return await sync_admin_service.dashboard(session)


@router.put("/settings", response_model=SyncDashboardOut)
async def update_sync_settings(
    body: SyncSettingsUpdate,
    session: AsyncSession = Depends(get_session),
    admin=Depends(require_admin),
):
    """写入同步配置（下一轮循环或进程重启后生效）

    Args:
        body: 参数值
        session: 会话参数
        admin: 管理员参数

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
    """触发一次后台同步任务并立即返回

    Args:
        task: 文本结果
        request: 请求参数
        session: 会话参数
        admin: 管理员参数

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        return await sync_admin_service.trigger_task(session, task, user_id=admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (
        sync_admin_service.SyncDisabledError,
        sync_admin_service.SyncBusyError,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

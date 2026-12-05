"""AI 解读缓存读取与生成端点"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.prompts.analysis_prompt import SPACE_INSTRUCTION, build_reader_instruction
from app.schemas.analysis import AnalysisOut
from app.services import analysis_service as svc
from app.services import reader_profile_service as rps
from app.services import space_service as space
from app.utils import rate_limit
from app.utils.auth import get_current_user, require_admin
from app.utils.datetimes import as_local_iso


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/analysis", tags=["analysis"])


def _cached_out(cached) -> AnalysisOut:
    """将缓存记录转为响应模型"""
    return AnalysisOut(
        scope=cached.scope,
        subject_key=cached.subject_key,
        title=cached.title or "",
        summary=cached.summary or "",
        findings=cached.findings or [],
        actions=cached.actions or [],
        cited_numbers=cached.cited_numbers or [],
        provider=cached.provider or "",
        cached=True,
        stale=False,
        generated_at=as_local_iso(cached.created_at) or "",
    )


# 空间解读（管理员）


@router.get("/space", response_model=AnalysisOut)
async def get_space_analysis(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """读取已生成的空间 AI 解读，未生成时返回 404

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    cached = await svc.load_cached(session, svc.SCOPE_SPACE, "")
    if cached is None:
        raise HTTPException(status_code=404, detail="尚未生成空间 AI 解读")
    return _cached_out(cached)


@router.post("/space", response_model=AnalysisOut)
async def generate_space_analysis(
    request: Request,
    force: bool = Query(default=False, description="忽略缓存强制重新生成"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """生成或刷新空间 AI 解读，事实未变时返回缓存

    Args:
        request: 请求参数
        force: 布尔结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _admin, limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")

    try:
        facts = await space.build_analysis_facts(session)
    except Exception as exc:
        logger.exception("space facts failed")
        # 异常文本含 SQL 与表结构细节，仅写入日志
        raise HTTPException(status_code=503, detail="空间数据读取失败，请稍后重试") from exc

    try:
        result = await svc.analyze(
            session,
            svc.SCOPE_SPACE,
            facts,
            instruction=SPACE_INSTRUCTION,
            force=force,
        )
    except Exception as exc:
        logger.exception("space analysis generation failed")
        raise HTTPException(status_code=503, detail="AI 解读生成失败，请稍后重试。") from exc
    return AnalysisOut(stale=False, **result.to_dict())


# 阅读画像（本人）


@router.get("/reader", response_model=AnalysisOut)
async def get_reader_analysis(
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """读取当前用户的阅读画像，仅限本人数据

    Args:
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    cached = await svc.load_cached(session, svc.SCOPE_READER, str(current_user.id))
    if cached is None:
        raise HTTPException(status_code=404, detail="尚未生成阅读画像")
    return _cached_out(cached)


@router.post("/reader", response_model=AnalysisOut)
async def generate_reader_analysis(
    request: Request,
    force: bool = Query(default=False, description="忽略缓存强制重新生成"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """生成或刷新当前用户的阅读画像

    Args:
        request: 请求参数
        force: 布尔结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    try:
        facts = await rps.build_reader_facts(session, current_user)
    except Exception as exc:
        logger.exception("reader facts failed")
        raise HTTPException(status_code=503, detail="借阅数据读取失败，请稍后重试") from exc

    if not facts["borrowing"]["total"]:
        raise HTTPException(
            status_code=422,
            detail="你还没有借阅记录，暂时无法生成阅读画像。",
        )

    rate_limit.check(request, current_user, limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")

    try:
        result = await svc.analyze(
            session,
            svc.SCOPE_READER,
            facts,
            instruction=build_reader_instruction(
                display_name=current_user.full_name or current_user.username,
                department=current_user.department,
                grade=current_user.grade,
            ),
            subject_key=str(current_user.id),
            force=force,
        )
    except Exception as exc:
        # 生成失败按依赖不可用处理，返回 503 与固定文案
        logger.exception("reader analysis generation failed")
        raise HTTPException(status_code=503, detail="AI 解读生成失败，请稍后重试。") from exc
    payload = AnalysisOut(**result.to_dict())
    # 在响应载荷中携带数据边界说明
    payload.scope_note = facts["scope_note"]
    payload.sufficient = facts["sufficient"]
    return payload

"""AI 解读层的 API。

设计上与确定性分析刻意分开：

- 确定性洞察用 `GET`（读快照，快、免费、可复核）；
- AI 解读用 `POST`（要调用 LLM，3–10 秒且花钱）—— 绝不随页面加载自动触发。

`GET` 只读取上次生成的结果，没有就返回 404 让前端提示"点按钮生成"。

权限：空间解读面向管理员（空间改造决策）；阅读画像只面向本人，
`user_id` 一律从 token 取，不接受前端传参 —— 否则任何人都能读别人的画像。
"""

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


# 空间解读（管理员）


@router.get("/space", response_model=AnalysisOut)
async def get_space_analysis(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """读取上次生成的空间 AI 解读。未生成过则 404（前端提示点按钮）。"""
    cached = await svc.load_cached(session, svc.SCOPE_SPACE, "")
    if cached is None:
        raise HTTPException(status_code=404, detail="尚未生成空间 AI 解读")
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


@router.post("/space", response_model=AnalysisOut)
async def generate_space_analysis(
    request: Request,
    force: bool = Query(default=False, description="忽略缓存强制重新生成"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """生成/刷新空间 AI 解读。

    事实先由 SQL 聚合算出，再交给 LLM 解读 —— LLM 不产生任何数字。
    输入事实未变时直接返回缓存，不会重复花钱。

    按 `rate_limit.ANALYSIS_LIMIT` 限流：这是登录主体能主动触发的真实计费调用，
    与对话限流分桶，否则「聊得多的人点不动生成按钮」这种耦合会凭空出现。
    """
    rate_limit.check(request, _admin, limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")

    try:
        facts = await space.build_analysis_facts(session)
    except Exception as exc:
        logger.exception("space facts failed")
        # 异常文本里有 SQL 与表结构细节，只进日志；客户端拿到可重试的通用提示。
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
        # 事实读取失败已收敛为 503（见上）；生成失败同样属「依赖不可用」，
        # 不能变成裸 500。文案沿用 analysis_service 里已有的同句，异常只进日志。
        logger.exception("space analysis generation failed")
        raise HTTPException(status_code=503, detail="AI 解读生成失败，请稍后重试。") from exc
    return AnalysisOut(stale=False, **result.to_dict())


# 阅读画像（本人）


@router.get("/reader", response_model=AnalysisOut)
async def get_reader_analysis(
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """读取本人的画像。只能读自己的 —— user_id 来自 token。"""
    cached = await svc.load_cached(session, svc.SCOPE_READER, str(current_user.id))
    if cached is None:
        raise HTTPException(status_code=404, detail="尚未生成阅读画像")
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


@router.post("/reader", response_model=AnalysisOut)
async def generate_reader_analysis(
    request: Request,
    force: bool = Query(default=False, description="忽略缓存强制重新生成"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    """生成/刷新本人的阅读画像。

    只使用该读者自己的借阅、偏好与推荐反馈。开放数据中的读者标识是匿名化占位值，
    与账号无法关联，因此画像不包含到馆、座位或研讨室数据 —— 这一点会随结果
    一起返回（`scope_note`），避免使用者误以为画像涵盖了全部行为。

    按 `rate_limit.ANALYSIS_LIMIT` 限流，且放在「没有借阅记录」那道 422 之后：
    没有借阅的人本来就生成不了画像，不该白占配额。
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
        # 与空间解读同一口径：生成失败是「依赖不可用」，返回 503 + 固定文案。
        logger.exception("reader analysis generation failed")
        raise HTTPException(status_code=503, detail="AI 解读生成失败，请稍后重试。") from exc
    payload = AnalysisOut(**result.to_dict())
    # 把数据边界写在载荷本身上，而不只是写在文档里。
    payload.scope_note = facts["scope_note"]
    payload.sufficient = facts["sufficient"]
    return payload

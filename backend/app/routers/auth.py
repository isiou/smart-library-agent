"""登录鉴权、用户资料维护与自助改密端点"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import get_session
from app.schemas.auth import (
    ChangePasswordRequest,
    PasswordChangeOut,
    UserProfileOut,
    UserProfileUpdate,
)
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import (
    create_access_token,
    get_current_user,
    get_password_hash,
    verify_password,
)


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# 对不存在的用户名也校验固定哈希以避免账号探测
_DUMMY_PASSWORD_HASH = "$2b$12$weTuI15mmgLMtRQwjkPkNuxJ2CCVD8NbjYrdlpJM3MfoK3r0Wk.qC"


@router.post("/login")
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_session),
):
    """校验用户名密码并签发访问令牌

    Args:
        request: 请求参数
        form_data: 参数值
        session: 会话参数

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    # 单 IP 统计全部尝试，账号桶仅记失败以避免共享出口误伤
    rate_limit.check(request, None, limit=rate_limit.LOGIN_IP_LIMIT, scope="login_ip")
    username_key = form_data.username.strip().lower()[:64]
    account_key = f"{rate_limit.identity_for(request, None)}:username:{username_key}"

    result = await session.execute(select(User).where(User.username == form_data.username))
    user = result.scalar_one_or_none()

    stored_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_ok = await asyncio.to_thread(verify_password, form_data.password, stored_hash)
    if user is None or not password_ok:
        # 仅失败时记账以防止扫号与换 IP 爆破
        rate_limit.check(
            request,
            None,
            limit=rate_limit.LOGIN_ACCOUNT_LIMIT,
            scope="login_account",
            identity=account_key,
        )
        rate_limit.check(
            request,
            None,
            limit=rate_limit.LOGIN_USER_LIMIT,
            scope="login_user",
            identity=f"username:{username_key}",
        )
        audit(
            "login",
            target=form_data.username[:64],
            result="failure",
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = create_access_token(data={"sub": user.username, "ver": user.token_version or 0})
    audit(
        "login",
        actor_id=user.id,
        target=user.username,
        result="success",
        request=request,
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": UserProfileOut.model_validate(user).model_dump(),
    }


@router.get("/me", response_model=UserProfileOut)
async def get_me(current_user: User = Depends(get_current_user)):
    """读取当前登录用户资料

    Args:
        current_user: 参数值

    Returns:
        处理结果
    """
    return UserProfileOut.model_validate(current_user)


@router.patch("/me", response_model=UserProfileOut)
async def update_me(
    request: Request,
    body: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """更新当前用户资料，审计仅记录字段名

    Args:
        request: 请求参数
        body: 参数值
        current_user: 参数值
        session: 会话参数

    Returns:
        处理结果
    """
    updates = body.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(current_user, field, value)
    if updates:
        await session.commit()
        await session.refresh(current_user)
        audit(
            "profile_update",
            actor_id=current_user.id,
            target=current_user.id,
            request=request,
            detail=",".join(sorted(updates)),
        )
    return UserProfileOut.model_validate(current_user)


@router.post("/password", response_model=PasswordChangeOut)
async def change_password(
    request: Request,
    body: ChangePasswordRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """校验旧密码后自助改密并自增 token_version 使旧令牌失效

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
    rate_limit.check(
        request,
        current_user,
        limit=rate_limit.LOGIN_ACCOUNT_LIMIT,
        scope="password_change",
    )
    if not await asyncio.to_thread(verify_password, body.old_password, current_user.password_hash):
        audit(
            "user_password_change",
            actor_id=current_user.id,
            target=current_user.id,
            result="failure",
            request=request,
        )
        raise HTTPException(status_code=400, detail="原密码不正确")
    if body.new_password == body.old_password:
        raise HTTPException(status_code=400, detail="新密码不能与旧密码相同")

    current_user.password_hash = await asyncio.to_thread(get_password_hash, body.new_password)
    current_user.token_version = int(current_user.token_version or 0) + 1
    await session.commit()
    audit(
        "user_password_change",
        actor_id=current_user.id,
        target=current_user.id,
        request=request,
        detail=f"token_version={current_user.token_version}",
    )
    return PasswordChangeOut(status="ok")

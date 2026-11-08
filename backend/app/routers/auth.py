"""登录端点：OAuth2 密码表单换取 JWT。"""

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

# 不存在的用户名也校验一次固定哈希，避免用响应时间判断账号是否存在。
_DUMMY_PASSWORD_HASH = "$2b$12$weTuI15mmgLMtRQwjkPkNuxJ2CCVD8NbjYrdlpJM3MfoK3r0Wk.qC"


@router.post("/login")
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_session),
):
    # 单 IP 限制所有登录尝试；账号桶只记失败，避免共享出口下正常登录被误伤。
    rate_limit.check(request, None, limit=rate_limit.LOGIN_IP_LIMIT, scope="login_ip")
    username_key = form_data.username.strip().lower()[:64]
    account_key = f"{rate_limit.identity_for(request, None)}:username:{username_key}"

    result = await session.execute(select(User).where(User.username == form_data.username))
    user = result.scalar_one_or_none()

    # bcrypt 故意很慢（约 50-250ms）。下放到线程池，避免一次登录把所有其他请求
    # 都卡在事件循环上。用户不存在时也校验固定哈希，避免时序泄漏账号是否存在。
    stored_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_ok = await asyncio.to_thread(verify_password, form_data.password, stored_hash)
    if user is None or not password_ok:
        # 失败才记账：IP + 用户名阻止单来源扫号，用户名桶阻止换 IP 继续试同一账号。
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
    audit("login", actor_id=user.id, target=user.username, result="success", request=request)
    # full_name（CT-08）：前端 displayName 优先用它，缺失时才回退 username；
    # 之前不回传导致该分支永远走不到，页面一律显示登录名。
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": UserProfileOut.model_validate(user).model_dump(),
    }


@router.get("/me", response_model=UserProfileOut)
async def get_me(current_user: User = Depends(get_current_user)):
    """读取当前登录用户资料。"""
    return UserProfileOut.model_validate(current_user)


@router.patch("/me", response_model=UserProfileOut)
async def update_me(
    request: Request,
    body: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """维护当前用户的显示名、院系、专业与年级。

    只接受这四个字段；审计只记录被修改的字段名，不记录字段值。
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
    """自助改密：校验旧密码，写入新哈希并自增 `token_version`。

    吊销语义与 `POST /admin/users/{id}/reset-password` 完全一致：`token_version`
    自增后，包括当前会话在内的**所有**已签发 token 立即失效（`_load_user_from_token`
    按 `ver` 严格比对）。这是刻意的——改密的意义就是让可能已外泄的旧凭据作废；
    前端在收到 200 后应清除本地令牌并引导重新登录。
    """
    # 防暴力猜旧密码：调用方已持有合法会话，风险是"会话被盗后穷举原口令"，
    # 按账号 10 次/10min 收紧；scope 独立成桶，不与登录、对话额度互相挤占。
    rate_limit.check(
        request,
        current_user,
        limit=rate_limit.LOGIN_ACCOUNT_LIMIT,
        scope="password_change",
    )
    # 旧密码错误与用户不存在时同样走一次校验：登录路径已经证明 verify_password
    # 对坏哈希返回 False 而不是抛异常，这里不必再垫 dummy 哈希——主体必然存在，
    # 不存在账号枚举的时序侧信道。
    #
    # 状态码用 400 而不是 401（契约线裁定，推翻其早先的 401 建议）：本仓前端把
    # 401 一律视为"会话失效"信号——`client.js` 的拦截器只豁免 `/auth/login`，
    # 其余 401 都会 `handleUnauthorized`（清会话 + 跳登录 + 「登录状态已过期」）。
    # 而这里的调用方必然已持有效 Bearer，错的只是请求附带的验证材料（旧口令），
    # 属"请求语义无效"；用 401 会把最常见的失败路径变成强制登出 + 语义相反的提示。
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

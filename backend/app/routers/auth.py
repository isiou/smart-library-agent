"""登录端点：OAuth2 密码表单换取 JWT。"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import get_session
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import create_access_token, verify_password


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
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {"username": user.username, "role": user.role},
    }

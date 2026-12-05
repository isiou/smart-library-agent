"""密码哈希、JWT 签发校验与 FastAPI 用户鉴权依赖"""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM, SECRET_KEY
from app.database.models import User
from app.database.session import get_session


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

# bcrypt 密码最大字节上限
MAX_PASSWORD_BYTES = 72


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """校验明文密码与 bcrypt 哈希是否匹配

    Args:
        plain_password: 明文密码
        hashed_password: 存储的 bcrypt 哈希

    Returns:
        布尔结果
    """
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def get_password_hash(password: str) -> str:
    """生成密码 bcrypt 哈希

    Args:
        password: 明文密码

    Raises:
        ValueError: 密码字节长度超过 `MAX_PASSWORD_BYTES`

    Returns:
        文本结果
    """
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"Password must be at most {MAX_PASSWORD_BYTES} bytes "
            f"(got {len(raw)}). Note that non-ASCII characters take multiple bytes."
        )
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")


def create_access_token(data: dict):
    """签发带过期时间的 JWT 访问令牌

    Args:
        data: 令牌载荷字典

    Returns:
        处理结果
    """
    to_encode = data.copy()
    expire = datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _credentials_exception() -> HTTPException:
    """构造 401 未授权异常"""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录凭据无效",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode_token(token: str) -> dict:
    """解码并校验 JWT 载荷"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError as e:
        raise _credentials_exception() from e
    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        raise _credentials_exception()
    return payload


async def _load_user_from_token(token: str, session: AsyncSession) -> User:
    """根据 JWT 令牌加载用户并校验 token_version"""
    payload = _decode_token(token)
    result = await session.execute(select(User).where(User.username == payload["sub"]))
    user = result.scalar_one_or_none()
    if user is None:
        raise _credentials_exception()
    try:
        token_version = int(payload.get("ver", 0))
    except (TypeError, ValueError):
        raise _credentials_exception() from None
    if token_version != int(user.token_version or 0):
        raise _credentials_exception()
    return user


async def get_current_user(token: str = Depends(oauth2_scheme), session: AsyncSession = Depends(get_session)):
    """强制鉴权用户依赖

    Args:
        token: Bearer 访问令牌
        session: 异步数据库会话

    Returns:
        处理结果
    """
    return await _load_user_from_token(token, session)


async def get_optional_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme_optional),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """可选鉴权用户依赖（仅无 Authorization 头时允许游客访问）

    Args:
        request: 当前 HTTP 请求
        token: 可选 Bearer 访问令牌
        session: 异步数据库会话

    Raises:
        HTTPException: 凭据存在但无效或过期时抛出 401

    Returns:
        处理结果
    """
    if token is None:
        # 拒绝携带非 Bearer 格式 Authorization 头的请求
        if request.headers.get("Authorization", "").strip():
            raise _credentials_exception()
        return None
    return await _load_user_from_token(token, session)


async def require_admin(current_user: User = Depends(get_current_user)):
    """管理员角色校验依赖

    Args:
        current_user: 当前登录用户

    Raises:
        HTTPException: 非管理员角色抛出 403

    Returns:
        处理结果
    """
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要管理员权限",
        )
    return current_user


def is_admin(user) -> bool:
    """判断主体是否具有管理员角色

    Args:
        user: 用户对象或 None

    Returns:
        布尔结果
    """
    return getattr(user, "role", "") == "admin"

"""密码哈希、JWT 编解码与用户依赖（必需登录 / 可选游客 / 管理员）。"""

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

# bcrypt 只看前 72 字节，且 Python 绑定在超长时抛 ValueError（不是截断）。超长密码
# 必须在入口处拒绝：否则异常会变成 500，而且只对真实存在的用户名抛出，等于一个
# 账号存在性探针。校验点见 app/schemas/admin.py 对 MAX_PASSWORD_BYTES 的使用。
MAX_PASSWORD_BYTES = 72


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """近似恒定耗时的密码校验；超长输入不抛异常。"""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        # 密码超长（bcrypt 5.x 抛错）或库里存的哈希格式坏了；两者都只表示校验不通过。
        return False


def get_password_hash(password: str) -> str:
    """生成 bcrypt 哈希；超过 `MAX_PASSWORD_BYTES` 的输入直接抛 `ValueError`。"""
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"Password must be at most {MAX_PASSWORD_BYTES} bytes "
            f"(got {len(raw)}). Note that non-ASCII characters take multiple bytes."
        )
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")


def create_access_token(data: dict):
    """按配置的有效期签发访问令牌。"""
    to_encode = data.copy()
    expire = datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _credentials_exception() -> HTTPException:
    """401 的统一出口。"""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录凭据无效",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode_token(token: str) -> dict:
    """校验 JWT 并返回声明；不可用时抛 401。"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError as e:
        raise _credentials_exception() from e
    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        raise _credentials_exception()
    return payload


async def _load_user_from_token(token: str, session: AsyncSession) -> User:
    """按 token 取用户，并校验 token_version。

    旧 token 没有 `ver` 时按 0 处理，部署后可平滑过渡；改密/重置让版本自增后，
    旧 token 立即失效。
    """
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
    """必需登录的用户依赖。"""
    return await _load_user_from_token(token, session)


async def get_optional_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme_optional),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """解析调用方，只有「凭据缺失」才算游客。

    凭据存在但无效或过期一律 401，不能降级为游客。
    回归绊线：静默降级会让端点（尤其是对话）返回 200 却丢弃用户的全部操作，
    用户既收不到重新登录的提示，也发现不了自己聊了半天什么都没保存。
    """
    if token is None:
        # OAuth2PasswordBearer(auto_error=False) 对非 Bearer 方案也返回 None；
        # 有 Authorization 头就说明调用方尝试过认证，必须按坏凭据拒绝。
        if request.headers.get("Authorization", "").strip():
            raise _credentials_exception()
        return None
    return await _load_user_from_token(token, session)


async def require_admin(current_user: User = Depends(get_current_user)):
    """要求管理员角色的依赖；非管理员返回 403。"""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要管理员权限",
        )
    return current_user


def is_admin(user) -> bool:
    """判断传入主体是否管理员，供「同一端点对管理员多给一些数据」的场合使用。

    接受 None 与非 User：`get_optional_user` 的游客也要能用同一个判断，两个页面
    据此决定草稿与未发布内容可见不可见。要求必须登录的端点仍走 `require_admin`。
    """
    return getattr(user, "role", "") == "admin"

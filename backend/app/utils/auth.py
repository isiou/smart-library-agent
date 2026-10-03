from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM, SECRET_KEY
from app.database.models import User
from app.database.session import get_session


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

# bcrypt only considers the first 72 bytes and its Python binding *raises*
# ValueError beyond that (it does not truncate). Anything longer must be
# rejected at the edge, otherwise the exception escapes as a 500 — and because
# it only fires for usernames that exist, it doubles as an account-existence
# oracle. See MAX_PASSWORD_BYTES usage in app/schemas/admin.py.
MAX_PASSWORD_BYTES = 72


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Constant-ish time password check. Never raises for oversized input."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        # Oversized password (bcrypt 5.x raises) or a malformed stored hash.
        # Both mean "this password does not authenticate".
        return False


def get_password_hash(password: str) -> str:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"Password must be at most {MAX_PASSWORD_BYTES} bytes "
            f"(got {len(raw)}). Note that non-ASCII characters take multiple bytes."
        )
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")


def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _credentials_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode_username(token: str) -> str:
    """Return a validated ``sub`` claim, or raise the 401 exception."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError as e:
        raise _credentials_exception() from e
    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        raise _credentials_exception()
    return username


async def get_current_user(token: str = Depends(oauth2_scheme), session: AsyncSession = Depends(get_session)):
    username = _decode_username(token)
    result = await session.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is None:
        raise _credentials_exception()
    return user


async def get_optional_user(
    token: str | None = Depends(oauth2_scheme_optional),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """Resolve the caller, treating only a *missing* credential as a guest.

    A credential that is present but invalid or expired is a 401, not a guest.
    Silently downgrading it made endpoints (notably chat) answer 200 while
    dropping everything the user did, with no signal to re-authenticate — the
    user kept chatting while nothing was saved.
    """
    if token is None:
        return None
    username = _decode_username(token)
    result = await session.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is None:
        raise _credentials_exception()
    return user


async def require_admin(current_user: User = Depends(get_current_user)):
    """Dependency that requires admin role. Returns 403 for non-admin users."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user

"""认证端点的请求/响应模型（自助改密）。

口令校验复用 `app/schemas/admin.py` 的 `_validate_password`：admin 重置与
自助改密是同一份口径，抄一份必然漂移（文案、字节上限将来只改一处）。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.admin import _validate_password


class UserProfileOut(BaseModel):
    """当前登录用户的资料；登录响应与 `GET /auth/me` 共用同一形状。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str | None = None
    role: str
    department: str | None = None
    major: str | None = None
    grade: str | None = None


class UserProfileUpdate(BaseModel):
    """`PATCH /api/v1/auth/me`：只允许维护读者基础资料。"""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=100)
    major: str | None = Field(default=None, max_length=100)
    grade: str | None = Field(default=None, max_length=20)

    @field_validator("*", mode="before")
    @classmethod
    def _strip_optional(cls, value):
        """去空白，并把空串归一成 None（表示清除该字段）。"""
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ChangePasswordRequest(BaseModel):
    """`POST /api/v1/auth/password` 的请求体。"""

    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

    _check_password = field_validator("new_password")(_validate_password)


class PasswordChangeOut(BaseModel):
    """改密成功响应。当前会话的 token 已随 `token_version` 自增而失效，
    前端收到 200 后应清除本地令牌并引导重新登录。"""

    status: Literal["ok"]

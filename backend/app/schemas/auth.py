"""认证端点的请求/响应模型（自助改密）。

口令校验复用 `app/schemas/admin.py` 的 `_validate_password`：admin 重置与
自助改密是同一份口径，抄一份必然漂移（文案、字节上限将来只改一处）。
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.admin import _validate_password


class ChangePasswordRequest(BaseModel):
    """`POST /api/v1/auth/password` 的请求体。"""

    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

    _check_password = field_validator("new_password")(_validate_password)


class PasswordChangeOut(BaseModel):
    """改密成功响应。当前会话的 token 已随 `token_version` 自增而失效，
    前端收到 200 后应清除本地令牌并引导重新登录。"""

    status: Literal["ok"]

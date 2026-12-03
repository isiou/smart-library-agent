"""认证端点请求与响应模型"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.admin import _validate_password


class UserProfileOut(BaseModel):
    """当前登录用户资料"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str | None = None
    role: str
    department: str | None = None
    major: str | None = None
    grade: str | None = None


class UserProfileUpdate(BaseModel):
    """更新读者基础资料请求体"""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=100)
    major: str | None = Field(default=None, max_length=100)
    grade: str | None = Field(default=None, max_length=20)

    @field_validator("*", mode="before")
    @classmethod
    def _strip_optional(cls, value):
        """去空白并将空串归一化为空值"""
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ChangePasswordRequest(BaseModel):
    """修改密码请求体"""

    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

    _check_password = field_validator("new_password")(_validate_password)


class PasswordChangeOut(BaseModel):
    """改密成功响应"""

    status: Literal["ok"]

"""活动中心的请求与响应模型"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetimeOptional
from app.services.activity_service import KINDS, STATUSES
from app.utils.datetimes import normalize_local_naive


def _validate_optional_http_url(value: str | None) -> str | None:
    """活动链接只允许 http(s)，空值表示未填写"""
    text = (value or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("链接必须是 http:// 或 https:// 开头的完整地址")
    return text


class ActivityBase(BaseModel):
    """活动录入的公共字段与校验"""

    title: str = Field(..., min_length=1, max_length=300)
    summary: str | None = Field(None, max_length=500)
    content: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    all_day: bool = False
    location: str | None = Field(None, max_length=200)
    organizer: str | None = Field(None, max_length=200)
    kind: str = "其他"
    registration_url: str | None = Field(None, max_length=500)
    cover_image_url: str | None = Field(None, max_length=500)
    status: str = "published"

    @field_validator("start_at", "end_at", mode="after")
    @classmethod
    def to_local_wall_clock(cls, v: datetime | None) -> datetime | None:
        """归一化为北京时间 naive

        Args:
            v: 参数值

        Returns:
            处理结果
        """
        return normalize_local_naive(v)

    @field_validator("registration_url", "cover_image_url")
    @classmethod
    def valid_optional_url(cls, v: str | None) -> str | None:
        """校验可选 HTTP URL

        Args:
            v: 参数值

        Returns:
            处理结果
        """
        return _validate_optional_http_url(v)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, v: str) -> str:
        """校验活动类型取值

        Args:
            v: 文本结果

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        if v not in KINDS:
            raise ValueError(f"活动类型必须是以下之一：{'、'.join(KINDS)}")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        """校验活动状态取值

        Args:
            v: 文本结果

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        if v not in STATUSES:
            raise ValueError(f"活动状态必须是以下之一：{'、'.join(STATUSES)}")
        return v

    @field_validator("end_at")
    @classmethod
    def end_after_start(cls, v: datetime | None, info) -> datetime | None:
        """结束时间早于开始时间是录入错误，不是合法数据

        Args:
            v: 参数值
            info: 参数值

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        start = info.data.get("start_at")
        if v is not None and start is not None and v < start:
            raise ValueError("end_at 不能早于 start_at")
        return v


class ActivityCreate(ActivityBase):
    """手动录入活动的请求体"""

    pass


class ActivityUpdate(BaseModel):
    """编辑对话框只提交改动过的字段，所以全部可选"""

    title: str | None = Field(None, min_length=1, max_length=300)
    summary: str | None = Field(None, max_length=500)
    content: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    all_day: bool | None = None
    location: str | None = Field(None, max_length=200)
    organizer: str | None = Field(None, max_length=200)
    kind: str | None = None
    registration_url: str | None = Field(None, max_length=500)
    cover_image_url: str | None = Field(None, max_length=500)
    status: str | None = None

    @field_validator("start_at", "end_at", mode="after")
    @classmethod
    def to_local_wall_clock(cls, v: datetime | None) -> datetime | None:
        """归一化为北京时间 naive

        Args:
            v: 参数值

        Returns:
            处理结果
        """
        return normalize_local_naive(v)

    @field_validator("registration_url", "cover_image_url")
    @classmethod
    def valid_optional_url(cls, v: str | None) -> str | None:
        """校验可选 HTTP URL

        Args:
            v: 参数值

        Returns:
            处理结果
        """
        return _validate_optional_http_url(v)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, v: str | None) -> str | None:
        """校验活动类型取值，允许为空

        Args:
            v: 参数值

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        if v is not None and v not in KINDS:
            raise ValueError(f"活动类型必须是以下之一：{'、'.join(KINDS)}")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str | None) -> str | None:
        """校验活动状态取值，允许为空

        Args:
            v: 参数值

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        if v is not None and v not in STATUSES:
            raise ValueError(f"活动状态必须是以下之一：{'、'.join(STATUSES)}")
        return v

    @field_validator("end_at")
    @classmethod
    def end_after_start(cls, v: datetime | None, info) -> datetime | None:
        """结束时间早于开始时间是录入错误，不是合法数据

        Args:
            v: 参数值
            info: 参数值

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        start = info.data.get("start_at")
        if v is not None and start is not None and v < start:
            raise ValueError("end_at 不能早于 start_at")
        return v


class ActivityOut(BaseModel):
    """一条活动的完整响应"""

    id: int
    title: str
    summary: str | None = None
    content: str | None = None
    start_at: LocalDatetimeOptional = None
    end_at: LocalDatetimeOptional = None
    all_day: bool | None = None
    location: str | None = None
    organizer: str | None = None
    kind: str | None = None
    registration_url: str | None = None
    cover_image_url: str | None = None
    source: str = "manual"
    source_url: str | None = None
    status: str = "published"
    # AI 整理状态及溯源字段
    refine_status: str | None = None
    refined_at: LocalDatetimeOptional = None
    refine_provider: str | None = None
    refine_notes: str | None = None
    field_evidence: dict | None = None
    field_verified: dict | None = None
    field_confidence: dict | None = None
    created_at: LocalDatetimeOptional = None
    updated_at: LocalDatetimeOptional = None

    model_config = {"from_attributes": True}


class ActivitySummaryOut(ActivityOut):
    """活动分页列表条目（省略正文）"""

    content: str | None = Field(default=None, exclude=True)


class ActivityListOut(BaseModel):
    """活动分页列表响应"""

    items: list[ActivitySummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20
    stats: dict = Field(default_factory=dict)


class ImportUrlsRequest(BaseModel):
    """批量 URL 导入请求体"""

    urls: list[str] = Field(default_factory=list, max_length=50)
    kind: str = ""
    # 导入后是否自动触发后台 AI 整理
    refine: bool = True
    refine_provider: str = ""


class ImportUrlsOut(BaseModel):
    """批量导入结果统计"""

    imported: list[dict] = Field(default_factory=list)
    skipped: list[dict] = Field(default_factory=list)
    failed: list[dict] = Field(default_factory=list)
    total: int = 0


class SyncRequest(BaseModel):
    """微信公众号同步请求体"""

    account: str = ""
    limit: int = Field(10, ge=1, le=50)
    refine: bool = True
    refine_provider: str = ""


class WechatStatusOut(BaseModel):
    """微信公众号同步配置状态"""

    provider: str
    configured: bool
    hint: str = ""


class RefineRequest(BaseModel):
    """批量 AI 整理请求体"""

    ids: list[int] = Field(default_factory=list, max_length=100)
    limit: int = Field(50, ge=1, le=200)
    provider: str = ""


class RefineOut(BaseModel):
    """AI 整理结果统计"""

    done: int = 0
    failed: int = 0
    skipped: int = 0
    total: int = 0
    # 原文回填未命中的待核对字段列表
    unverified_fields: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list)
    status: str = ""
    reason: str = ""

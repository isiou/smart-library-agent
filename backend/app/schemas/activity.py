"""活动中心的请求/响应模型。"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetimeOptional
from app.services.activity_service import KINDS, STATUSES
from app.utils.datetimes import normalize_local_naive


def _validate_optional_http_url(value: str | None) -> str | None:
    """活动链接只允许 http(s)，空值表示未填写。"""
    text = (value or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("链接必须是 http:// 或 https:// 开头的完整地址")
    return text


class ActivityBase(BaseModel):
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
        return normalize_local_naive(v)

    @field_validator("registration_url", "cover_image_url")
    @classmethod
    def valid_optional_url(cls, v: str | None) -> str | None:
        return _validate_optional_http_url(v)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, v: str) -> str:
        if v not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        if v not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        return v

    @field_validator("end_at")
    @classmethod
    def end_after_start(cls, v: datetime | None, info) -> datetime | None:
        """结束时间早于开始时间是录入错误，不是合法数据。"""
        start = info.data.get("start_at")
        if v is not None and start is not None and v < start:
            raise ValueError("end_at 不能早于 start_at")
        return v


class ActivityCreate(ActivityBase):
    pass


class ActivityUpdate(BaseModel):
    """编辑对话框只提交改动过的字段，所以全部可选。"""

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
        return normalize_local_naive(v)

    @field_validator("registration_url", "cover_image_url")
    @classmethod
    def valid_optional_url(cls, v: str | None) -> str | None:
        return _validate_optional_http_url(v)

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, v: str | None) -> str | None:
        if v is not None and v not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str | None) -> str | None:
        if v is not None and v not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        return v

    @field_validator("end_at")
    @classmethod
    def end_after_start(cls, v: datetime | None, info) -> datetime | None:
        """结束时间早于开始时间是录入错误，不是合法数据。

        原先这条规则只写在 `ActivityCreate` 上，更新可以写出 `end_at < start_at`。
        破坏它会让该活动永远进不了「进行中」（`effective_end` 必然小于 `start_at`），
        反而落进「往期」—— `activity_service._apply_when` 的 ongoing / past
        互补关系正是以 `end_at >= start_at` 为前提。

        局限：只能比较同一个请求里同时出现的两个字段；只提交 `end_at`
        （不带 `start_at`）时无从比较，需由路由层对照库中已有的 `start_at`。
        """
        start = info.data.get("start_at")
        if v is not None and start is not None and v < start:
            raise ValueError("end_at 不能早于 start_at")
        return v


class ActivityOut(BaseModel):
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
    # AI 整理状态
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
    """列表条目：不带 `content` 正文。

    正文是抓取的整篇文章（动辄数千字），一页 20 条等于把整份活动内容
    传一遍；列表卡片只消费 `summary`。`exclude=True` 让该字段在序列化时
    整个消失，详情走 `GET /activities/{id}` 取完整条目。
    """

    content: str | None = Field(default=None, exclude=True)


class ActivityListOut(BaseModel):
    items: list[ActivitySummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20
    stats: dict = Field(default_factory=dict)


class ImportUrlsRequest(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=50)
    kind: str = ""
    # 导入后是否在后台跑 AI 整理（重排正文 + 重抽字段）。默认开。
    refine: bool = True
    refine_provider: str = ""


class ImportUrlsOut(BaseModel):
    imported: list[dict] = Field(default_factory=list)
    skipped: list[dict] = Field(default_factory=list)
    failed: list[dict] = Field(default_factory=list)
    total: int = 0


class SyncRequest(BaseModel):
    account: str = ""
    limit: int = Field(10, ge=1, le=50)
    refine: bool = True
    refine_provider: str = ""


class WechatStatusOut(BaseModel):
    provider: str
    configured: bool
    hint: str = ""


class RefineRequest(BaseModel):
    """批量整理请求。`ids` 为空时整理所有待整理的。"""

    ids: list[int] = Field(default_factory=list, max_length=100)
    limit: int = Field(50, ge=1, le=200)
    provider: str = ""


class RefineOut(BaseModel):
    done: int = 0
    failed: int = 0
    skipped: int = 0
    total: int = 0
    # 哪些字段的依据在原文中找不到 —— 管理员应重点核对这几项。
    unverified_fields: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list)
    status: str = ""
    reason: str = ""

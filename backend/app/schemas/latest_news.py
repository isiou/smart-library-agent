"""最新消息列表、详情、编辑与同步运行状态的模型"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.schemas.datetimes import LocalDatetime, LocalDatetimeOptional
from app.utils.datetimes import normalize_local_naive


def _zero_if_none(value):
    """把计数列里的 NULL 当成 0"""
    return 0 if value is None else value


class LatestNewsOut(BaseModel):
    """一条最新消息的完整响应"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    title: str
    summary: str | None = None
    content: str | None = None
    content_html: str | None = None
    source_url: str
    source: str = "library_official"
    published_at: LocalDatetimeOptional = None
    status: str
    review_reason: str | None = None
    reviewed_at: LocalDatetimeOptional = None
    updated_at: LocalDatetimeOptional = None


class LatestNewsSummaryOut(BaseModel):
    """列表用的消息摘要"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    title: str
    summary: str | None = None
    source_url: str
    source: str = "library_official"
    published_at: LocalDatetimeOptional = None
    status: str
    review_reason: str | None = None
    reviewed_at: LocalDatetimeOptional = None


class LatestNewsListOut(BaseModel):
    """最新消息分页列表"""

    items: list[LatestNewsSummaryOut]
    total: int
    page: int
    size: int


class LatestNewsUpdate(BaseModel):
    """管理员编辑消息的请求体"""

    title: str | None = Field(default=None, min_length=1, max_length=500)
    category: str | None = Field(default=None, pattern="^(latest|notice|lecture)$")
    summary: str | None = Field(default=None, max_length=2000)
    content: str | None = Field(default=None, max_length=30000)
    published_at: datetime | None = None
    status: str | None = Field(default=None, pattern="^(published|withdrawn|rejected|pending)$")
    source_url: HttpUrl | None = None

    @field_validator("published_at")
    @classmethod
    def to_local_wall_clock(cls, value: datetime | None) -> datetime | None:
        """归一化为北京时间 naive

        Args:
            value: 参数值

        Returns:
            处理结果
        """
        return normalize_local_naive(value)


class LatestNewsSyncOut(BaseModel):
    """一次同步运行的结果"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger: str
    status: str
    started_at: LocalDatetime
    finished_at: LocalDatetimeOptional = None
    # 将数据库 NULL 计数转换为 0
    fetched: int = 0
    added: int = 0
    published: int = 0
    rejected: int = 0
    pending: int = 0
    error: str | None = None

    _coerce_counts = field_validator("fetched", "added", "published", "rejected", "pending", mode="before")(
        _zero_if_none
    )


class LatestNewsStatsOut(BaseModel):
    """各状态消息计数与最近同步"""

    total: int
    published: int
    pending: int
    withdrawn: int
    rejected: int
    last_sync: LatestNewsSyncOut | None = None

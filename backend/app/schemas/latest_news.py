"""最新消息列表、详情、编辑与同步运行状态的接口模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.schemas.datetimes import LocalDatetime, LocalDatetimeOptional
from app.utils.datetimes import normalize_local_naive


def _zero_if_none(value):
    """把计数列里的 NULL 当成 0。

    `LatestNewsSyncRun` 的五个计数列是 `Column(Integer, default=0)` —— 那个默认值
    只在 INSERT 时由 ORM 补上，列本身允许 NULL（建表语句里就是 `INTEGER`，
    没有 NOT NULL）。所以任何绕过 ORM 默认值的写入（手工 SQL、将来加列时忘了默认值）
    都会留下 NULL，而 `published: int = 0` 会直接拒绝它：

        ValidationError: Input should be a valid integer [input_value=None]

    症状是 `/admin/status` 500，而列表接口照常 —— 又是一次「只有一个接口坏」。

    不改成 `int | None`：前端拿计数是要做算术和展示的，null 会到处传下去。
    也不给列加 NOT NULL：SQLite 不支持 ALTER COLUMN，那要重建整张表。
    在这里归一成 0 代价最小，而且语义上是对的 —— 「不知道发布了多少」就当作 0。
    """
    return 0 if value is None else value


class LatestNewsOut(BaseModel):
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
    items: list[LatestNewsSummaryOut]
    total: int
    page: int
    size: int


class LatestNewsUpdate(BaseModel):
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
        return normalize_local_naive(value)


class LatestNewsSyncOut(BaseModel):
    """一次同步运行的结果。

    `from_attributes` 不能漏：这个模型是拿 SQLAlchemy 的 `LatestNewsSyncRun`
    直接 `model_validate()` 出来的，没有这一行 pydantic 会拒绝 ORM 对象：

        ValidationError: Input should be a valid dictionary or instance of
        LatestNewsSyncOut [type=model_type, input_value=<LatestNewsSyncRun ...>]

    症状是 `/api/v1/latest-news/admin/status` 直接 500 —— 而列表接口仍然正常，
    所以看起来像「只有状态接口坏了」。同类模型（`LatestNewsOut`、
    `LatestNewsSummaryOut`）都带了这一行，唯独这个漏了。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger: str
    status: str
    started_at: LocalDatetime
    finished_at: LocalDatetimeOptional = None
    # 五个计数列在库里允许 NULL，见 `_zero_if_none`。
    fetched: int = 0
    added: int = 0
    published: int = 0
    rejected: int = 0
    pending: int = 0
    error: str | None = None

    # 必须 `mode="before"`：默认是 `after`（类型校验之后），而 `None` 在类型校验
    # 那一步就被拒了，校验器根本轮不到执行 —— 加上去也照样 500。
    _coerce_counts = field_validator("fetched", "added", "published", "rejected", "pending", mode="before")(
        _zero_if_none
    )


class LatestNewsStatsOut(BaseModel):
    total: int
    published: int
    pending: int
    withdrawn: int
    rejected: int
    # 直接标注成模型类型，而不是 `dict | None`。
    # 写成 dict 的话调用方必须先 `model_validate(...).model_dump()` 手工转一道，
    # 而那个手工转换正是上面那个 500 的来源。让 pydantic 自己接 ORM 对象即可。
    last_sync: LatestNewsSyncOut | None = None

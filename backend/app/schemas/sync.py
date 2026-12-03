"""同步管理面板请求与响应模型"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class SyncRunOut(BaseModel):
    """同步运行记录"""

    id: int
    task: str
    trigger: str
    status: str
    started_at: str
    finished_at: str | None = None
    duration_seconds: float | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    summary_text: str = ""
    error: str | None = None


class SyncTaskOut(BaseModel):
    """同步任务配置与状态"""

    key: str
    label: str
    description: str
    enabled: bool
    active: bool
    editable: bool
    interval_hours: float
    months: int | None = None
    config_source: str
    last_run: SyncRunOut | None = None
    next_run_at: str | None = None
    running: bool = False


class SyncWechatOut(BaseModel):
    """公众号同步配置状态"""

    provider: str
    configured: bool
    hint: str = ""
    last_run: SyncRunOut | None = None


class SyncContentOut(BaseModel):
    """内容库规模统计"""

    knowledge_total: int
    knowledge_official: int
    regulations_total: int
    regulations_official: int
    reading_total: int
    reading_official: int
    reading_external: int
    reading_projects: int
    latest_news_total: int
    latest_news_published: int
    latest_news_pending: int
    highlights_groups: int
    highlights_items: int
    activities_total: int
    activities_draft: int


class SyncDashboardOut(BaseModel):
    """同步管理仪表盘数据"""

    online_data_mode: str
    online_data_enabled: bool
    tasks: list[SyncTaskOut]
    wechat: SyncWechatOut
    runs: list[SyncRunOut]
    content: SyncContentOut


class SyncTaskSettingIn(BaseModel):
    """同步任务可写配置"""

    task: Literal["latest_news", "catalog_highlights", "official_content"]
    enabled: bool
    interval_hours: float = Field(ge=1, le=168)
    months: int | None = Field(default=None, ge=1, le=120)


class SyncSettingsUpdate(BaseModel):
    """批量写入同步配置请求体"""

    tasks: list[SyncTaskSettingIn] = Field(min_length=1, max_length=3)


class SyncTriggerOut(BaseModel):
    """手动触发同步回执"""

    task: str
    status: str
    run_id: int | None = None

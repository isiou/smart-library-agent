"""同步管理面板的请求与响应模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class SyncRunOut(BaseModel):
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
    provider: str
    configured: bool
    hint: str = ""
    last_run: SyncRunOut | None = None


class SyncContentOut(BaseModel):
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
    online_data_mode: str
    online_data_enabled: bool
    tasks: list[SyncTaskOut]
    wechat: SyncWechatOut
    runs: list[SyncRunOut]
    content: SyncContentOut


class SyncTaskSettingIn(BaseModel):
    task: Literal["latest_news", "catalog_highlights", "official_content"]
    enabled: bool
    interval_hours: float = Field(ge=1, le=168)
    months: int | None = Field(default=None, ge=1, le=120)


class SyncSettingsUpdate(BaseModel):
    tasks: list[SyncTaskSettingIn] = Field(min_length=1, max_length=3)


class SyncTriggerOut(BaseModel):
    task: str
    status: str
    run_id: int | None = None

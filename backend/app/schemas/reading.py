"""官网阅读活动档案的响应模型。"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel


class ReadingArticleOut(BaseModel):
    id: int
    project_key: str
    project_label: str
    title: str
    summary: str | None = None
    published_at: date | None = None
    source_url: str
    is_external: bool = False

    model_config = {"from_attributes": True}


class ReadingProjectOut(BaseModel):
    key: str
    label: str
    count: int


class ReadingListOut(BaseModel):
    enabled: bool
    items: list[ReadingArticleOut]
    total: int
    page: int
    size: int
    projects: list[ReadingProjectOut]

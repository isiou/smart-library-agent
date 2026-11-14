"""统一的分页响应外壳。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PageOut[T](BaseModel):
    """一页数据及其分页元信息。"""

    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20

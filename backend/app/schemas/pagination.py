"""统一的分页响应外壳。

新端点统一返回 `items / total / page / size`；既有端点可以在不破坏字段的前提下
继承本模型，或保持原响应形状作为兼容层。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PageOut[T](BaseModel):
    """一页数据及其分页元信息。"""

    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20

"""规章制度条目的请求与响应模型。"""

from datetime import date

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetime
from app.schemas.pagination import PageOut


class RegulationResponse(BaseModel):
    """一条规章的响应结构。"""

    id: int
    title: str
    content: str
    category: str
    effective_date: date | None = None
    source_url: str | None = None
    is_vectorized: bool = False
    # 内容已保存但语义索引未建立时的可读提示；索引正常为 None。前端不消费该字段。
    index_warning: str | None = None
    created_at: LocalDatetime

    model_config = {"from_attributes": True}


class RegulationCreate(BaseModel):
    """新建规章的请求体。"""

    title: str
    content: str
    category: str = "borrowing"
    effective_date: date | None = None


class RegulationUpdate(BaseModel):
    """更新规章的请求体，未提交字段保持原值。"""

    title: str | None = None
    content: str | None = None
    category: str | None = None
    effective_date: date | None = None


class RegulationSearchResult(PageOut[RegulationResponse]):
    """规章集合分页；`items/total/page/size` 与统一分页模型一致。"""

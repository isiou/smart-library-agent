"""规章制度请求与响应模型"""

from datetime import date

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetime
from app.schemas.pagination import PageOut


class RegulationResponse(BaseModel):
    """规章制度条目响应模型"""

    id: int
    title: str
    content: str
    category: str
    effective_date: date | None = None
    source_url: str | None = None
    is_vectorized: bool = False
    # 语义索引构建异常提示
    index_warning: str | None = None
    created_at: LocalDatetime

    model_config = {"from_attributes": True}


class RegulationCreate(BaseModel):
    """新建规章制度请求体"""

    title: str
    content: str
    category: str = "borrowing"
    effective_date: date | None = None


class RegulationUpdate(BaseModel):
    """更新规章制度请求体"""

    title: str | None = None
    content: str | None = None
    category: str | None = None
    effective_date: date | None = None


class RegulationSearchResult(PageOut[RegulationResponse]):
    """规章制度分页响应"""

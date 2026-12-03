"""馆藏检索响应模型"""

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetimeOptional
from app.schemas.pagination import PageOut


class LocationResponse(BaseModel):
    """馆藏架位信息"""

    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


class BookResponse(BaseModel):
    """馆藏书目响应"""

    id: int
    title: str
    author: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    category: str | None = None
    description: str | None = None
    status: str
    call_no: str | None = None
    marc_no: str | None = None
    # 基于索书号推导的架位文本
    shelf_address: str | None = None
    location: LocationResponse | None = None
    created_at: LocalDatetimeOptional = None

    model_config = {"from_attributes": True}


class BookSearchResult(PageOut[BookResponse]):
    """书目分页列表响应"""


class BookCategoryStat(BaseModel):
    """分类馆藏统计项"""

    category: str
    count: int


class BookStats(BaseModel):
    """全馆册数与已分类统计"""

    total_books: int
    categorized_books: int

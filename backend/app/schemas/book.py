"""馆藏检索的响应模型：书目、架位、分页结果与分类统计。"""

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetimeOptional
from app.schemas.pagination import PageOut


class LocationResponse(BaseModel):
    """一处馆藏架位。"""

    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


class BookResponse(BaseModel):
    """一条馆藏书目。"""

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
    # 无 Location 行时，由 call_no 合成的架位描述（见 routers/books.py）。
    shelf_address: str | None = None
    location: LocationResponse | None = None
    created_at: LocalDatetimeOptional = None

    model_config = {"from_attributes": True}


class BookSearchResult(PageOut[BookResponse]):
    """书目集合分页；`items/total/page/size` 与统一分页模型一致。"""


class BookCategoryStat(BaseModel):
    """一个馆藏分类及其册数。"""

    category: str
    count: int


class BookStats(BaseModel):
    """全馆册数与已分类册数。"""

    total_books: int
    categorized_books: int

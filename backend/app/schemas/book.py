"""馆藏检索的响应模型：书目、架位、分页结果与分类统计。"""

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetimeOptional
from app.schemas.pagination import PageOut


class LocationResponse(BaseModel):
    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


class BookResponse(BaseModel):
    id: int
    title: str
    author: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    category: str | None = None
    description: str | None = None
    status: str
    # 索书号与书目记录号。开放数据导入的 45 万条馆藏都有索书号，而中文图书馆按
    # 索书号排架，所以 call_no 就是读者实际需要的架位。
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
    """一个馆藏分类及其册数。

    存在的理由是分类取值必须由后端给出：45 万册导入馆藏的分类是中图法类目
    （`I 文学` / `T 工业技术` …），前端硬编码的英文分类只命中 22 册种子书。
    """

    category: str
    count: int


class BookStats(BaseModel):
    """全馆册数与已分类册数。

    分类接口只统计非空分类，前端不能用分类求和代替全馆总数；否则未分类的
    几百册会让检索首页与后台统计显示两个不同的数字。
    """

    total_books: int
    categorized_books: int

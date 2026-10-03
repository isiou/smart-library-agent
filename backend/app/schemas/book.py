from datetime import datetime

from pydantic import BaseModel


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
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class BookSearchResult(BaseModel):
    items: list[BookResponse]
    total: int

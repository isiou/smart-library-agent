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
    location: LocationResponse | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class BookSearchResult(BaseModel):
    items: list[BookResponse]
    total: int

"""规章制度条目的接口模型。"""

from datetime import date

from pydantic import BaseModel

from app.schemas.datetimes import LocalDatetime


class RegulationResponse(BaseModel):
    id: int
    title: str
    content: str
    category: str
    effective_date: date | None = None
    source_url: str | None = None
    is_vectorized: bool = False
    created_at: LocalDatetime

    model_config = {"from_attributes": True}


class RegulationCreate(BaseModel):
    title: str
    content: str
    category: str = "borrowing"
    effective_date: date | None = None


class RegulationUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    category: str | None = None
    effective_date: date | None = None


class RegulationSearchResult(BaseModel):
    items: list[RegulationResponse]
    total: int

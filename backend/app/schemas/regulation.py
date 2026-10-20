"""规章制度条目的接口模型。"""

from datetime import date, datetime

from pydantic import BaseModel


class RegulationResponse(BaseModel):
    id: int
    title: str
    content: str
    category: str
    effective_date: date | None = None
    is_vectorized: bool = False
    created_at: datetime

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

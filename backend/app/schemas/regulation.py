from datetime import date, datetime

from pydantic import BaseModel

class RegulationResponse(BaseModel):
    id: int
    title: str
    content: str
    category: str
    effective_date: date | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class RegulationSearchResult(BaseModel):
    items: list[RegulationResponse]
    total: int

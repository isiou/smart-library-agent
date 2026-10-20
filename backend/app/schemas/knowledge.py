"""知识库条目与公众号导入的接口模型。"""

from datetime import datetime

from pydantic import BaseModel


class KnowledgeEntryCreate(BaseModel):
    title: str
    content: str
    category: str = "general"
    source: str = "manual"


class KnowledgeEntryUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    category: str | None = None


class KnowledgeEntryResponse(BaseModel):
    id: int
    title: str
    content: str
    category: str
    source: str
    source_url: str | None = None
    is_vectorized: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WechatImportRequest(BaseModel):
    url: str | None = None
    title: str | None = None
    content: str | None = None

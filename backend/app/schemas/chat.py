from pydantic import BaseModel

class SessionCreate(BaseModel):
    title: str | None = None


class SessionResponse(BaseModel):
    id: str
    title: str | None
    created_at: str

    model_config = {"from_attributes": True}


class MessageRequest(BaseModel):
    session_id: str
    content: str


class MessageResponse(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    tools_used: str | None = None
    retrieved_docs: str | None = None
    created_at: str

    model_config = {"from_attributes": True}

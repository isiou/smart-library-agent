from pydantic import BaseModel, Field


class SessionCreate(BaseModel):
    title: str | None = None


class SessionResponse(BaseModel):
    id: str
    title: str | None
    created_at: str

    model_config = {"from_attributes": True}


class MessageRequest(BaseModel):
    session_id: str
    # Bounded so a single turn cannot push an arbitrarily large payload at the model.
    content: str = Field(..., min_length=1, max_length=8000)
    # Whether to send prior turns as context. Defaults to True so the API default
    # matches the UI (the chat view always sent keep_context=true, making the old
    # False default unreachable in practice).
    keep_context: bool = True
    # Reader profile use is explicit and independently controllable from chat history.
    use_reader_profile: bool = True
    # Virtual-librarian persona (Tier 1.4). Unknown values fall back to the default
    # rather than erroring, so an older client keeps working.
    persona: str | None = Field(default=None, max_length=40)


class MessageResponse(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    tools_used: str | None = None
    retrieved_docs: str | None = None
    # Structured RAG citations rendered as the "参考 N 条来源" panel.
    sources: list[dict] | None = None
    created_at: str

    model_config = {"from_attributes": True}

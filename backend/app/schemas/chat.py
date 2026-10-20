"""对话接口模型：会话、消息请求、附件与消息响应。"""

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
    # 提问时的三个开关，都由前端输入框给出。
    #
    # 深度思考：本轮启用 provider 的思考模式（会显著变慢且更贵，默认关闭）。
    # 联网搜索：本轮允许模型使用联网搜索补充馆藏与规章之外的信息。
    # attachment_id：`POST /chat/attachments` 返回的 id，本轮把它抽出的文本一并注入。
    deep_think: bool = False
    web_search: bool = False
    attachment_id: str | None = Field(default=None, max_length=64)


class AttachmentResponse(BaseModel):
    """附件抽取结果。`text` 不回传 —— 前端只需要预览与字数。"""

    id: str
    name: str
    chars: int
    preview: str


class MessageResponse(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    # 结构化工具步骤（历史回放用）：[{tool, status, summary}]；summary 是服务端算好的一行结果。
    tool_steps: list[dict] | None = None
    # Structured RAG citations rendered as the "参考 N 条来源" panel.
    sources: list[dict] | None = None
    # 这条用户消息带过的附件名（只存名字，不存正文）；助手消息上恒为 None。
    attachment_name: str | None = None
    # 助手消息的思考内容与耗时（开了「深度思考」才有）；用户消息上恒为 None。
    reasoning: str | None = None
    reasoning_seconds: int | None = None
    created_at: str

    model_config = {"from_attributes": True}

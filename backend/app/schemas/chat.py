"""对话接口模型：会话、消息请求、附件与消息响应。"""

from pydantic import BaseModel, Field, field_validator


class SessionCreate(BaseModel):
    title: str | None = None


class SessionUpdate(BaseModel):
    """会话重命名 / 置顶；两个字段都可单独出现。"""

    title: str | None = Field(default=None, max_length=200)
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("会话标题不能为空")
        return value


class SessionIdsRequest(BaseModel):
    session_ids: list[str] = Field(..., min_length=1, max_length=100)

    @field_validator("session_ids")
    @classmethod
    def _clean_ids(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            value = (raw or "").strip()
            if not value:
                raise ValueError("会话 id 不能为空")
            if len(value) > 64:
                raise ValueError("会话 id 过长")
            if value not in cleaned:
                cleaned.append(value)
        return cleaned


class PinSessionsRequest(SessionIdsRequest):
    pinned: bool


class SessionResponse(BaseModel):
    id: str
    title: str | None
    created_at: str
    updated_at: str
    pinned: bool = False

    model_config = {"from_attributes": True}


class MessageRequest(BaseModel):
    session_id: str
    # 有上限，避免一轮请求把任意大的载荷推给模型。
    content: str = Field(..., min_length=1, max_length=8000)
    # 是否带上此前轮次作为上下文。默认 True 与前端一致：页面一直传
    # keep_context=true，旧的 False 默认值实际上永远走不到。
    keep_context: bool = True
    # 是否使用读者画像，与是否保留对话历史相互独立。
    use_reader_profile: bool = True
    # 虚拟馆员人格（Tier 1.4）。未知取值退回默认而不是报错，旧客户端仍然可用。
    persona: str | None = Field(default=None, max_length=40)
    # 提问时的三个开关，都由前端输入框给出。
    #
    # 深度思考：本轮启用 provider 的思考模式（会显著变慢且更贵，默认关闭）。
    # 联网搜索：本轮允许模型使用联网搜索补充馆藏与规章之外的信息。
    # attachment_ids：`POST /chat/attachments` 返回的 id 列表，随本轮消息一并注入。
    deep_think: bool = False
    web_search: bool = False
    attachment_ids: list[str] = Field(default_factory=list, max_length=8)


class AttachmentResponse(BaseModel):
    """附件上传结果。`text` 与原始字节不回传 —— 前端只需要预览与元数据。"""

    id: str
    name: str
    mime: str
    size: int
    kind: str
    chars: int
    preview: str
    # 登录用户的附件已在本机落盘，可凭 id 下载；游客附件只在进程内。
    downloadable: bool = False


class ChatCapabilities(BaseModel):
    """对话页可用的输入能力，由后端配置决定；前端据此隐藏入口。"""

    thinking_enabled: bool
    reasoning_effort: str | None = None
    image_input: bool = False
    max_attachments: int = 4


class MessageResponse(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    # 结构化工具步骤（历史回放用）：[{tool, status, summary}]；summary 是服务端算好的一行结果。
    tool_steps: list[dict] | None = None
    # 思考与工具按发生顺序的完整时间线；旧消息为空，前端退回 reasoning + tool_steps。
    process_steps: list[dict] | None = None
    # 结构化 RAG 引用，渲染成「参考 N 条来源」面板。
    sources: list[dict] | None = None
    # 结构化结果卡片：[{kind, mode, items}]。书目字段由工具提供，模型不参与。
    cards: list[dict] | None = None
    # 旧消息只有一个附件名时的兼容字段；新消息用下面的 `attachments` 列表。
    attachment_name: str | None = None
    # 这条用户消息带过的附件摘要：[{id,name,mime,size,kind}]；助手消息上恒为 None。
    attachments: list[dict] | None = None
    # 助手消息的思考内容与耗时（开了「深度思考」才有）；用户消息上恒为 None。
    reasoning: str | None = None
    reasoning_seconds: int | None = None
    created_at: str

    model_config = {"from_attributes": True}

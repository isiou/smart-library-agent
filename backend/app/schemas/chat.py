"""对话会话、消息、附件与能力配置模型"""

from pydantic import BaseModel, Field, field_validator


class SessionCreate(BaseModel):
    """创建会话请求体"""

    title: str | None = None


class SessionUpdate(BaseModel):
    """更新会话标题或置顶状态请求体"""

    title: str | None = Field(default=None, max_length=200)
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value):
        """去除标题信息"""
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("会话标题不能为空")
        return value


class SessionIdsRequest(BaseModel):
    """批量会话操作 ID 列表请求体"""

    session_ids: list[str] = Field(..., min_length=1, max_length=100)

    @field_validator("session_ids")
    @classmethod
    def _clean_ids(cls, values: list[str]) -> list[str]:
        """清理ids信息"""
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
    """批量置顶会话请求体"""

    pinned: bool


class SessionResponse(BaseModel):
    """会话响应模型"""

    id: str
    title: str | None
    created_at: str
    updated_at: str
    pinned: bool = False

    model_config = {"from_attributes": True}


class MessageRequest(BaseModel):
    """发送对话消息请求体"""

    session_id: str
    # 单轮文本输入字符上限
    content: str = Field(..., min_length=1, max_length=8000)
    keep_context: bool = True
    # 是否启用读者画像注入
    use_reader_profile: bool = True
    # 虚拟馆员人格标识（未知值回退默认）
    persona: str | None = Field(default=None, max_length=40)
    deep_think: bool = False
    web_search: bool = False
    attachment_ids: list[str] = Field(default_factory=list, max_length=8)


class AttachmentResponse(BaseModel):
    """对话附件上传响应"""

    id: str
    name: str
    mime: str
    size: int
    kind: str
    chars: int
    preview: str
    # 原文件是否支持鉴权下载
    downloadable: bool = False


class ChatCapabilities(BaseModel):
    """前端对话输入能力开关"""

    thinking_enabled: bool
    reasoning_effort: str | None = None
    image_input: bool = False
    max_attachments: int = 4


class MessageResponse(BaseModel):
    """历史对话消息响应模型"""

    id: int
    session_id: str
    role: str
    content: str
    # 工具调用摘要步骤列表
    tool_steps: list[dict] | None = None
    # 思考与工具交错时间线
    process_steps: list[dict] | None = None
    # 参考来源引用列表
    sources: list[dict] | None = None
    # 结构化结果卡片列表
    cards: list[dict] | None = None
    # 单附件名称（兼容历史消息）
    attachment_name: str | None = None
    # 多附件摘要列表
    attachments: list[dict] | None = None
    # 深度思考正文与耗时（秒）
    reasoning: str | None = None
    reasoning_seconds: int | None = None
    created_at: str

    model_config = {"from_attributes": True}

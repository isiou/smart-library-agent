"""知识库条目与公众号导入的请求与响应模型。"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetime
from app.schemas.pagination import PageOut


# 知识库分类与来源的唯一取值。库里存的就是界面显示的中文，前后端不再做二次映射。
KNOWLEDGE_CATEGORIES = ("通用资料", "常见问题", "图书馆公告", "规章制度")
CATEGORY_ALIASES = {
    "general": "通用资料",
    "faq": "常见问题",
    "feq": "常见问题",
    "announcement": "图书馆公告",
    "regulation": "规章制度",
}
KNOWLEDGE_SOURCES = ("手动录入", "PDF 文档导入", "公众号文章导入", "图书馆官网")
SOURCE_ALIASES = {
    "manual": "手动录入",
    "pdf": "PDF 文档导入",
    "wechat": "公众号文章导入",
    "library_official": "图书馆官网",
    "official": "图书馆官网",
}


def normalize_knowledge_category(value: str) -> str:
    """归一化分类；未知值直接报错，而不是静默写成通用资料。"""
    key = (value or "").strip()
    key = CATEGORY_ALIASES.get(key.lower(), key)
    if key not in KNOWLEDGE_CATEGORIES:
        raise ValueError(f"分类必须是 {' / '.join(KNOWLEDGE_CATEGORIES)}")
    return key


def normalize_knowledge_source(value: str) -> str:
    """归一化来源；未知值直接报错。"""
    key = (value or "").strip()
    key = SOURCE_ALIASES.get(key.lower(), key)
    if key not in KNOWLEDGE_SOURCES:
        raise ValueError(f"来源必须是 {' / '.join(KNOWLEDGE_SOURCES)}")
    return key


class KnowledgeEntryCreate(BaseModel):
    """新建知识条目的请求体。"""

    title: str = Field(..., min_length=1)
    content: str
    category: str = "通用资料"
    source: str = "手动录入"

    @field_validator("title", mode="after")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("标题不能为空")
        return text

    @field_validator("category")
    @classmethod
    def _normalize_category(cls, value: str) -> str:
        return normalize_knowledge_category(value)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        return normalize_knowledge_source(value)


class KnowledgeEntryUpdate(BaseModel):
    """更新知识条目的请求体，未提交字段保持原值。"""

    title: str | None = Field(None, min_length=1)
    content: str | None = None
    category: str | None = None

    @field_validator("title", mode="after")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("标题不能为空")
        return text

    @field_validator("category")
    @classmethod
    def _normalize_category(cls, value: str | None) -> str | None:
        return None if value is None else normalize_knowledge_category(value)


class KnowledgeEntryResponse(BaseModel):
    """一条知识库条目的响应结构。"""

    id: int
    title: str
    content: str
    category: str
    source: str
    source_url: str | None = None
    is_vectorized: bool
    # 内容已保存但语义索引未建立时的可读提示；索引正常为 None。前端不消费该字段。
    index_warning: str | None = None
    # 处理状态：processing（PDF 抽取中）/ completed / failed。
    status: str = "completed"
    created_at: LocalDatetime
    updated_at: LocalDatetime

    model_config = {"from_attributes": True}


class KnowledgeListOut(PageOut[KnowledgeEntryResponse]):
    """知识库列表分页；`items/total/page/size` 与统一分页模型一致。"""


class KnowledgeStatsOut(BaseModel):
    """知识库总览统计。"""

    total: int
    indexed: int
    unindexed: int
    categories: int


class WechatImportRequest(BaseModel):
    """公众号链接或粘贴正文的导入请求体。"""

    url: str | None = None
    title: str | None = None
    content: str | None = None

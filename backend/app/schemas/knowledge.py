"""知识库条目与导入请求响应模型"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetime
from app.schemas.pagination import PageOut


# 知识库分类与来源规范枚举及别名映射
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


def _normalize_choice(value: str, aliases: dict[str, str], valid: tuple[str, ...], label: str) -> str:
    """将枚举别名归一化并校验取值合法性"""
    key = (value or "").strip()
    key = aliases.get(key.lower(), key)
    if key not in valid:
        raise ValueError(f"{label}必须是 {' / '.join(valid)}")
    return key


def normalize_knowledge_category(value: str) -> str:
    """归一化并校验知识库分类

    Args:
        value: 文本结果

    Returns:
        文本结果
    """
    return _normalize_choice(value, CATEGORY_ALIASES, KNOWLEDGE_CATEGORIES, "分类")


def normalize_knowledge_source(value: str) -> str:
    """归一化并校验知识库来源

    Args:
        value: 文本结果

    Returns:
        文本结果
    """
    return _normalize_choice(value, SOURCE_ALIASES, KNOWLEDGE_SOURCES, "来源")


class KnowledgeEntryCreate(BaseModel):
    """创建知识库条目请求体"""

    title: str = Field(..., min_length=1)
    content: str
    category: str = "通用资料"
    source: str = "手动录入"

    @field_validator("title", mode="after")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        """去除标题信息"""
        text = value.strip()
        if not text:
            raise ValueError("标题不能为空")
        return text

    @field_validator("category")
    @classmethod
    def _normalize_category(cls, value: str) -> str:
        """归一化分类信息"""
        return normalize_knowledge_category(value)

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        """归一化来源信息"""
        return normalize_knowledge_source(value)


class KnowledgeEntryUpdate(BaseModel):
    """更新知识库条目请求体"""

    title: str | None = Field(None, min_length=1)
    content: str | None = None
    category: str | None = None

    @field_validator("title", mode="after")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        """去除标题信息"""
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("标题不能为空")
        return text

    @field_validator("category")
    @classmethod
    def _normalize_category(cls, value: str | None) -> str | None:
        """归一化分类信息"""
        return None if value is None else normalize_knowledge_category(value)


class KnowledgeEntryResponse(BaseModel):
    """知识库条目响应模型"""

    id: int
    title: str
    content: str
    category: str
    source: str
    source_url: str | None = None
    is_vectorized: bool
    # 语义索引构建异常提示
    index_warning: str | None = None
    # 条目处理状态（processing / completed / failed）
    status: str = "completed"
    created_at: LocalDatetime
    updated_at: LocalDatetime

    model_config = {"from_attributes": True}


class KnowledgeListOut(PageOut[KnowledgeEntryResponse]):
    """知识库条目分页响应"""


class KnowledgeStatsOut(BaseModel):
    """知识库条目数量统计"""

    total: int
    indexed: int
    unindexed: int
    categories: int


class WechatImportRequest(BaseModel):
    """微信公众号文章导入请求体"""

    url: str | None = None
    title: str | None = None
    content: str | None = None

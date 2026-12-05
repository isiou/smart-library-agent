"""长期记忆的模型：读者画像、推荐反馈、自定义记忆与阅读偏好"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


MemoryKind = Literal["fact", "preference", "goal", "dislike"]


def _clean_tags(values: list[str], *, limit: int = 10) -> list[str]:
    """清洗标签：去空白、去重并限制数量与长度"""
    cleaned: list[str] = []
    for raw in values or []:
        value = (raw or "").strip()
        if not value:
            continue
        if len(value) > 30:
            raise ValueError("标签长度不能超过 30 个字符")
        if value not in cleaned:
            cleaned.append(value)
    if len(cleaned) > limit:
        raise ValueError(f"标签最多 {limit} 个")
    return cleaned


class MemoryItemCreate(BaseModel):
    """新建自定义记忆条目的请求体"""

    model_config = ConfigDict(extra="forbid")

    kind: MemoryKind = "fact"
    title: str = Field(..., max_length=100)
    content: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list)
    pinned: bool = False
    active: bool = True

    @field_validator("title", "content", mode="before")
    @classmethod
    def _strip_text(cls, value):
        """去除文本信息"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("title")
    @classmethod
    def _title_required(cls, value: str) -> str:
        """标题required信息"""
        if not value:
            raise ValueError("记忆标题不能为空")
        return value

    @field_validator("tags")
    @classmethod
    def _tags(cls, values: list[str]) -> list[str]:
        """tags信息"""
        return _clean_tags(values)


class MemoryItemUpdate(BaseModel):
    """更新自定义记忆条目的请求体"""

    model_config = ConfigDict(extra="forbid")

    kind: MemoryKind | None = None
    title: str | None = Field(default=None, max_length=100)
    content: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = None
    pinned: bool | None = None
    active: bool | None = None

    @field_validator("title", "content", mode="before")
    @classmethod
    def _strip_text(cls, value):
        """去除文本信息"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("title")
    @classmethod
    def _title_required(cls, value: str | None) -> str | None:
        """标题required信息"""
        if value is not None and not value:
            raise ValueError("记忆标题不能为空")
        return value

    @field_validator("tags")
    @classmethod
    def _tags(cls, values: list[str] | None) -> list[str] | None:
        """tags信息"""
        return None if values is None else _clean_tags(values)


class MemoryItemOut(BaseModel):
    """一条自定义记忆的响应结构"""

    id: int
    kind: MemoryKind
    title: str
    content: str
    tags: list[str]
    pinned: bool
    active: bool
    source: str
    created_at: str | None
    updated_at: str | None


def _clean_list(values: list[str], *, limit: int, label: str) -> list[str]:
    """清洗偏好列表：去空白、去重并限制数量与长度"""
    cleaned: list[str] = []
    for raw in values or []:
        value = (raw or "").strip()
        if not value:
            continue
        if len(value) > 50:
            raise ValueError(f"{label}最多 50 个字符")
        if value not in cleaned:
            cleaned.append(value)
    if len(cleaned) > limit:
        raise ValueError(f"{label}最多 {limit} 项")
    return cleaned


class ReadingPreferencesUpdate(BaseModel):
    """整体替换阅读偏好的请求体"""

    model_config = ConfigDict(extra="forbid")

    favorite_categories: list[str] = Field(default_factory=list)
    favorite_authors: list[str] = Field(default_factory=list)
    formats: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)

    @field_validator("favorite_categories")
    @classmethod
    def _categories(cls, values: list[str]) -> list[str]:
        """categories信息"""
        return _clean_list(values, limit=20, label="常用分类")

    @field_validator("favorite_authors")
    @classmethod
    def _authors(cls, values: list[str]) -> list[str]:
        """authors信息"""
        return _clean_list(values, limit=10, label="偏好作者")

    @field_validator("formats")
    @classmethod
    def _formats(cls, values: list[str]) -> list[str]:
        """formats信息"""
        return _clean_list(values, limit=10, label="体裁")

    @field_validator("languages")
    @classmethod
    def _languages(cls, values: list[str]) -> list[str]:
        """languages信息"""
        return _clean_list(values, limit=10, label="语言")

    @field_validator("notes", mode="before")
    @classmethod
    def _strip_notes(cls, value):
        """去除notes信息"""
        return value.strip() if isinstance(value, str) else value


class ReadingPreferencesOut(ReadingPreferencesUpdate):
    """阅读偏好响应"""

    updated_at: str | None = None


class RecommendationFeedbackRequest(BaseModel):
    """推荐图书反馈的请求体"""

    book_title: str
    interested: bool = True


class ProfileVisibility(BaseModel):
    """资料可见性设置"""

    profile_visibility: Literal["public", "peers", "private"] = "peers"
    show_affiliation: bool = False


class ProfileVisibilityUpdate(BaseModel):
    """更新资料可见性的请求体"""

    profile_visibility: Literal["public", "peers", "private"]
    show_affiliation: bool = False


class ProfileResponse(BaseModel):
    """读者完整画像摘要"""

    user_id: int
    username: str
    full_name: str | None
    department: str | None
    major: str | None
    grade: str | None
    preferences: dict | None
    tags: list[dict]  # 偏好标签字典列表
    borrowing_categories: list[str]
    recent_recommendations: list[dict]
    # 对话长期记忆条目总数
    memory_count: int = 0
    visibility: ProfileVisibility = Field(default_factory=ProfileVisibility)

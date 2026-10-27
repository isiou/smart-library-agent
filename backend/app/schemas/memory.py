"""长期记忆接口模型：读者画像与推荐反馈。"""

from typing import Literal

from pydantic import BaseModel, Field


class RecommendationFeedbackRequest(BaseModel):
    book_title: str
    interested: bool = True


class ProfileVisibility(BaseModel):
    profile_visibility: Literal["public", "peers", "private"] = "peers"
    show_affiliation: bool = False


class ProfileVisibilityUpdate(BaseModel):
    profile_visibility: Literal["public", "peers", "private"]
    show_affiliation: bool = False


class ProfileResponse(BaseModel):
    user_id: int
    username: str
    full_name: str | None
    department: str | None
    major: str | None
    grade: str | None
    preferences: dict | None
    tags: list[dict]  # [{tag, weight, source}]
    borrowing_categories: list[str]
    recent_recommendations: list[dict]
    # 对话记忆条目数：它不在页面上逐条展示，但决定「清空全部记忆」是否有实际内容。
    memory_count: int = 0
    visibility: ProfileVisibility = Field(default_factory=ProfileVisibility)

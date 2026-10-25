"""长期记忆接口模型：读者画像与推荐反馈。"""

from pydantic import BaseModel


class RecommendationFeedbackRequest(BaseModel):
    book_title: str
    interested: bool = True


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

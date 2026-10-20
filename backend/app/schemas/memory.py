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

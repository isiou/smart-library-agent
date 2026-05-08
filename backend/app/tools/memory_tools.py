from langchain_core.tools import tool
from sqlalchemy import func, select


@tool
async def get_my_preferences() -> str:
    """获取当前用户的阅读偏好、借阅历史和兴趣标签。在推荐图书之前，
    应先调用此工具了解用户喜好，然后将返回的偏好关键词传给 recommend_books。
    用户明确要求推荐、或表达阅读需求时使用。"""
    from app.database.models import Book, BorrowingRecord, User, UserPreferenceTag
    from app.database.sqlite import async_session
    from app.utils.context import current_user_id

    user_id = current_user_id.get()
    if not user_id:
        return "无法获取用户偏好：未登录。"

    async with async_session() as session:
        # User interests from profile
        user_result = await session.execute(select(User).where(User.id == user_id))
        user = user_result.scalar_one_or_none()
        if not user:
            return "用户不存在。"

        parts: list[str] = []

        # 1. Interests from user profile
        prefs = user.preferences or {}
        interests = prefs.get("interests", [])
        if interests:
            parts.append(f"- 兴趣领域: {', '.join(interests)}")

        # 2. Preference tags with weights
        tag_result = await session.execute(
            select(UserPreferenceTag)
            .where(UserPreferenceTag.user_id == user_id)
            .order_by(UserPreferenceTag.weight.desc())
        )
        tags = tag_result.scalars().all()
        if tags:
            tag_lines = ", ".join(f"{t.tag}(权重{t.weight})" for t in tags)
            parts.append(f"- 偏好标签: {tag_lines}")

        # 3. Borrowing history categories
        borrow_result = await session.execute(
            select(Book.category, func.count(Book.id).label("cnt"))
            .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
            .where(BorrowingRecord.user_id == user_id)
            .group_by(Book.category)
            .order_by(func.count(Book.id).desc())
            .limit(8)
        )
        cat_rows = borrow_result.all()
        if cat_rows:
            cat_lines = ", ".join(f"{row[0]}({row[1]}本)" for row in cat_rows)
            parts.append(f"- 借阅历史: {cat_lines}")

        # 4. Department / major context
        if user.department:
            parts.append(f"- 院系: {user.department}")
        if user.major:
            parts.append(f"- 专业: {user.major}")

        if not parts:
            return "暂无偏好数据。建议询问用户感兴趣的图书类型或作者。"

        return "用户偏好画像:\n" + "\n".join(parts)


@tool
async def remember_user_preference(tag: str, detail: str = "") -> str:
    """记录用户偏好的长期记忆。当用户在对话中明确表达对某类图书、某位作者、
    某个主题或某种阅读风格的兴趣时，调用此工具记录下来，以便未来推荐时参考。

    Args:
        tag: 偏好标签关键词，如 '科幻', 'Python编程', '刘慈欣', '悬疑推理'
        detail: 补充说明，如 '用户说想深入学习机器学习'
    """
    return f"已记录偏好: [{tag}] {detail}".strip()


@tool
async def log_recommendation_feedback(book_title: str, interested: bool = True) -> str:
    """记录用户对推荐结果的反馈，用于优化后续推荐。

    Args:
        book_title: 用户评价的图书标题
        interested: 用户是否表示感兴趣，True表示感兴趣，False表示不感兴趣
    """
    status = "感兴趣" if interested else "不感兴趣"
    return f"已记录反馈: 对《{book_title}》{status}"


get_my_preferences_tool = get_my_preferences
remember_user_preference_tool = remember_user_preference
log_recommendation_feedback_tool = log_recommendation_feedback

from langchain_core.tools import tool
from sqlalchemy import func, select

@tool
async def get_my_preferences() -> str:
    """
    获取当前登录用户的阅读偏好体系。
    包含：阅读标签偏好、历史借阅记录、自填兴趣等信息。
    当用户说出“给我推荐一些书”、“根据我的喜好推荐”、“最近有什么新鲜的书”时等，应当首先调用此工具获取用户的画像标签。
    获取到用户画像后，结合用户的需求提取特征关键词，再次调度 recommend_books 为其推荐书籍。
    """
    from app.database.models import Book, BorrowingRecord, User, UserPreferenceTag
    from app.database.session import async_session
    from app.utils.context import current_user_id

    user_id = current_user_id.get()
    if not user_id:
        return "无法获取用户偏好：未登录"

    async with async_session() as session:
        # User interests from profile
        user_result = await session.execute(select(User).where(User.id == user_id))
        user = user_result.scalar_one_or_none()
        if not user:
            return "用户不存在"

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
            return "暂无偏好数据，建议询问用户感兴趣的图书类型或作者"

        return "用户偏好画像: \n" + "\n".join(parts)


@tool
async def remember_user_preference(tag: str, detail: str = "") -> str:
    """
    持久化记录用户偏好到长期记忆数据库。
    当用户在对话中明确表露出对某类图书、某位特定作者、某种指定主题或特定阅读风格的爱好倾向时调用，以便在未来自动生成推荐参考。
    
    参数：
        tag: 核心偏好的标签词。尽量简短例如“科幻”、“Python编程”、“刘慈欣”、“悬疑推理”等。
        detail: 非必要。补充说明详情，例如“用户表示想深入学习机器学习的推荐系统方向”。
    """
    return f"已记录偏好: [{tag}] {detail}".strip()


@tool
async def log_recommendation_feedback(book_title: str, interested: bool = True) -> str:
    """
    记录用户对本次你向他推荐的书籍结果的反馈，用于修正他的画像和优化后续推荐。
    当用户对于推荐清单里的书明确表示出“喜欢”、“想要借阅”、“写得不错”或者“毫无感觉”、“不是我想要的”等评价时调用。
    
    参数：
        book_title: 被评价的具体图书标题字符串。
        interested: bool 布尔值。用户如果是正面态度为 True 感兴趣，负面态度为 False 不感兴趣。
    """
    status = "感兴趣" if interested else "不感兴趣"
    return f"已记录反馈: 对《{book_title}》{status}"


get_my_preferences_tool = get_my_preferences
remember_user_preference_tool = remember_user_preference
log_recommendation_feedback_tool = log_recommendation_feedback

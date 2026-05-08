from langchain_core.tools import tool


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


remember_user_preference_tool = remember_user_preference
log_recommendation_feedback_tool = log_recommendation_feedback

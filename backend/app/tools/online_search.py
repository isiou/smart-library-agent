from langchain_core.tools import tool


@tool
async def search_books_online(query: str) -> str:
    """在线搜索互联网上的图书信息和书评。当前功能开发中，暂不可用。

    Args:
        query: 搜索关键词，如 '2024年畅销科幻小说'
    """
    return "在线图书搜索功能正在开发中，目前仅支持馆内图书检索。如需要，可使用 recommend_books 工具进行馆内推荐。"


online_search_tool = search_books_online

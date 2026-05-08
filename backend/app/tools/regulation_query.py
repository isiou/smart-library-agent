from langchain_core.tools import tool

from app.services.rag_service import RAGService


@tool
def query_regulations(query: str) -> str:
    """搜索图书馆规章制度、正式政策和处罚条款。当用户询问关于图书馆的规则、
    政策、罚款、借阅限制、开放时间等规定性问题时使用此工具。
    参数 query 是自然语言搜索查询。"""
    result = RAGService.retrieve(query, collection_name="regulations")
    if result is None:
        return "规章制度检索服务暂不可用。"
    context = result.get("context", "")
    if not context:
        return "未找到相关规章制度。"
    return context


regulation_query_tool = query_regulations

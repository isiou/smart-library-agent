from langchain_core.tools import tool

from app.services.rag_service import RAGService


@tool
def search_knowledge_base(query: str) -> str:
    """搜索图书馆知识库，获取相关信息。当用户询问一般的图书馆服务、常见问题(FAQ)、阅读指南或非正式的帮助信息时使用此工具。对于正式的规章制度或处罚条款，请使用 query_regulations 工具。参数 query 是自然语言搜索查询。"""
    result = RAGService.retrieve(query)
    if result is None:
        return "知识库检索服务暂不可用。"
    context = result.get("context", "")
    if not context:
        return "未在知识库中找到相关信息。"
    return context

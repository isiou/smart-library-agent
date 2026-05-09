from langchain_core.tools import tool

from app.services.rag_service import RAGService

@tool
def search_knowledge_base(query: str) -> str:
    """搜索图书馆知识库，获取服务指南和常见问题。当用户询问图书馆服务、操作步骤、
    常见问题（FAQ）、阅读指南等非正式帮助信息时使用此工具。
    对于正式的规章制度和处罚条款，请换用 query_regulations。
    参数 query 为自然语言搜索查询。"""
    result = RAGService.retrieve(query)
    if result is None:
        return "知识库检索服务暂不可用。"
    context = result.get("context", "")
    if not context:
        return "未在知识库中找到相关信息。"
    return context

from langchain_core.tools import tool

from app.services.rag_service import RAGService


@tool
def search_knowledge_base(query: str) -> str:
    """
    通过 RAG 检索搜索图书馆知识库，获取服务指南和常规回答。
    当用户询问图书馆的一般服务、办证指南、操作步骤、常见问题问答等常规参考信息时调用此工具。
    如果是涉及具体的规章制度、明文政策或处罚规定，请优先使用 query_regulations 工具，若无结果则再次使用本工具。
    注意：若调用本工具后未获取到与用户问题相关的回答时，使用 query_regulations 工具进行规章制度补充查询，以确保用户问题得到充分回答。
    参数 query 为自然语言搜索查询，尽量保持问题意图完整。
    """
    result = RAGService.retrieve(query)
    context = result.get("context", "")
    if not context:
        return "未在知识库中找到相关信息"
    return context

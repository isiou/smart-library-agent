from langchain_core.tools import tool

from app.services.rag_service import RAGService

@tool
def search_knowledge_base(query: str) -> str:
    """搜索图书馆知识库和规章制度，获取相关信息。当用户询问图书馆的规则、流程、开放时间、
    借阅方法、费用、服务等政策类问题时，应该使用此工具。参数 query 是自然语言搜索查询。"""
    result = RAGService.retrieve(query)
    context = result.get("context", "")
    if not context:
        return "未在知识库中找到相关信息。"
    return context

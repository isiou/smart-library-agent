from langchain_core.tools import tool

from app.services.rag_service import RAGService

@tool
def query_regulations(query: str) -> str:
    """
    通过 RAG 检索搜索图书馆规章制度，获取正式政策和处罚条款。
    当用户询问诸如借阅超期、丢书赔偿规则、闭馆政策、罚款金额等正式规定性问题时使用此工具。
    若本工具无结果，则可再次使用 search_knowledge_base 工具进行补充查询。
    参数 query 为自然语言搜索查询关键词或完整的问句，如“图书超期怎么罚款”等。
    """
    result = RAGService.retrieve(query, collection_name="regulations")
    context = result.get("context", "")
    if not context:
        return "未找到相关规章制度"
    return context


regulation_query_tool = query_regulations

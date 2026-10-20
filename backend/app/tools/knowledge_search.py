"""知识库与规章检索工具。

规章与知识库的差别只有 ChromaDB collection 名，所以是一个带 `scope` 参数的工具，
而不是两个同形工具互相把模型导向对方 —— 那会让每个政策问题都跑两轮 RAG：
两次嵌入加两次重排。`scope="all"` 只做一次嵌入并联合重排。
"""

from __future__ import annotations

import asyncio

from langchain_core.tools import tool

from app.services.rag_service import (
    KNOWLEDGE_COLLECTION,
    REGULATIONS_COLLECTION,
    RAGService,
)
from app.utils.context import get_sources_collector


_SCOPES = {
    "knowledge": [KNOWLEDGE_COLLECTION],
    "regulations": [REGULATIONS_COLLECTION],
    "all": [REGULATIONS_COLLECTION, KNOWLEDGE_COLLECTION],
}

_EMPTY_MESSAGES = {
    "knowledge": "未在知识库中找到相关信息",
    "regulations": "未找到相关规章制度",
    "all": "未在知识库或规章制度中找到相关信息",
}


@tool
async def search_knowledge_base(query: str, scope: str = "all") -> str:
    """
    用途：检索图书馆规章制度与服务知识库，为回答提供可追溯依据。
    适用场景：用户询问借阅规则、开放时间、办事流程、服务指南或常见问题。
    参数：query 为完整的自然语言问题；scope 为检索范围，可选 all（默认）、regulations（正式规章）或 knowledge（服务知识）。
    使用方式：除非用户明确限定信息类型，使用 scope="all" 一次检索即可，不要为同一问题重复调用。
    返回值里每条资料以 `[参考 N]` 标注序号；**最终回答若依据了某条资料，必须在对应该句末尾保留
    该 `[参考 N]` 编号**（前端据此渲染可点击的来源角标），不要丢弃或改写序号。
    """
    resolved_scope = (scope or "all").strip().lower()
    collections = _SCOPES.get(resolved_scope)
    if collections is None:
        return f"scope 参数无效（{scope!r}），应为 all、regulations 或 knowledge 之一"

    # RAGService 是同步的（ChromaDB 与 sentence-transformers），必须下放线程。
    result = await asyncio.to_thread(RAGService.retrieve_multi, query, collections)

    # 引用元数据不能塞进工具返回给模型的字符串里，那会污染上下文；改为发布到
    # 请求作用域的收集器，由对话端点在流结束时读取（见 `app/utils/context.py`）。
    collector = get_sources_collector()
    if collector is not None:
        collector.add(result.get("sources") or [])

    context = result.get("context", "")
    if not context:
        return _EMPTY_MESSAGES[resolved_scope]
    return context

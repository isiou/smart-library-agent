"""Knowledge-base / regulation retrieval tool.

``query_regulations`` used to be a near-identical twin of ``search_knowledge_base``
(differing only in the ChromaDB collection name), and both docstrings told the
model to call the other one on a miss. That guaranteed a doubled RAG round-trip —
two embeddings and two reranks — for every policy question. They are now one tool
with a ``scope`` argument, and ``scope="all"`` embeds once and reranks jointly.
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
    """
    resolved_scope = (scope or "all").strip().lower()
    collections = _SCOPES.get(resolved_scope)
    if collections is None:
        return f"scope 参数无效（{scope!r}），应为 all、regulations 或 knowledge 之一"

    # RAGService is synchronous (ChromaDB + sentence-transformers).
    result = await asyncio.to_thread(RAGService.retrieve_multi, query, collections)

    # Citation metadata cannot travel through the tool's string return value
    # without polluting the model's context, so publish it to the request-scoped
    # collector that the chat handler reads (see app/utils/context.py).
    collector = get_sources_collector()
    if collector is not None:
        collector.add(result.get("sources") or [])

    context = result.get("context", "")
    if not context:
        return _EMPTY_MESSAGES[resolved_scope]
    return context

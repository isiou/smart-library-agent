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
    通过 RAG 检索搜索图书馆规章制度与知识库，获取正式政策、处罚条款、服务指南和常规问答。

    参数 scope 用于限定检索范围，取值：
        "all"（默认，推荐）    — 同时检索规章制度与知识库，一次性返回最相关结果；
        "regulations"          — 仅检索正式规章制度（借阅超期、丢书赔偿、开馆时间、罚款金额等）；
        "knowledge"            — 仅检索知识库（办证指南、操作步骤、常见问答等）。
    除非用户明确只要某一类信息，否则使用默认值 "all" 即可，不要重复调用本工具。

    参数 query 为自然语言搜索查询，尽量保持问题意图完整，例如“图书超期怎么罚款”。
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

"""知识库与规章检索工具。

规章与知识库的差别只有 ChromaDB collection 名，所以是一个带 `scope` 参数的工具，
而不是两个同形工具互相把模型导向对方 —— 那会让每个政策问题都跑两轮 RAG：
两次嵌入加两次重排。`scope="all"` 只做一次嵌入并联合重排。
"""

from __future__ import annotations

import logging
import re

from langchain_core.tools import tool

from app.services.rag_service import (
    KNOWLEDGE_COLLECTION,
    REGULATIONS_COLLECTION,
    RAGService,
)
from app.utils.context import get_sources_collector
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)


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
    """用途：检索图书馆规章制度与服务知识库，为回答提供可追溯依据。
    适用：借阅规则、开放时间、办事流程、服务指南与常见问题。
    不适用：特藏与地方文献用 special_collection_search；活动用 list_activities；官网资讯用 search_latest_news。
    参数：query 为完整的自然语言问题；scope 取 all（默认，规章与知识库联合检索）、regulations 或 knowledge。
    返回：按相关度排序的资料正文，每条带 [参考 N] 序号；无结果时明确说明。
    边界：除非用户明确只要某一类信息，使用 scope="all" 检索一次，不要为覆盖两类而重复调用。
    """
    resolved_scope = (scope or "all").strip().lower()
    collections = _SCOPES.get(resolved_scope)
    if collections is None:
        return f"scope 参数无效（{scope!r}），应为 all、regulations 或 knowledge 之一"

    # RAGService 是同步的（ChromaDB 与 sentence-transformers），必须下放线程。
    try:
        result = await run_rag(RAGService.retrieve_multi, query, collections)
    except Exception:
        # 一次 Ollama 502 不应该让整轮对话变成错误；交给模型说明检索暂不可用。
        logger.exception("knowledge retrieval failed")
        return "知识库检索暂时不可用，请稍后重试；已有资料仍可继续浏览。"

    if result.get("error"):
        logger.warning("knowledge retrieval unavailable for collections %s", collections)
        return "知识库检索暂时不可用，请稍后重试；已有资料仍可继续浏览。"

    # 引用元数据不能塞进工具返回给模型的字符串里，那会污染上下文；改为发布到
    # 请求作用域的收集器，由对话端点在流结束时读取（见 `app/utils/context.py`）。
    context = result.get("context", "")
    collector = get_sources_collector()
    if collector is not None:
        sources = result.get("sources") or []
        assigned = collector.add(sources)
        # 本次检索的编号从 1 开始，而一轮里可能检索多次：把局部编号改写成全局编号，
        # 否则第二次检索的 `[参考 1]` 与第一次撞号，角标会指向错误的来源。
        # 必须一次性替换；逐个 replace 会把刚换出的新编号再次改写，造成级联错号。
        renumber = {
            int(source["index"]): int(global_index)
            for source, global_index in zip(sources, assigned, strict=False)
            if source.get("index") is not None
        }
        if renumber:
            context = re.sub(
                r"\[参考 (\d+)\]",
                lambda match: f"[参考 {renumber.get(int(match.group(1)), int(match.group(1)))}]",
                context,
            )

    if not context:
        return _EMPTY_MESSAGES[resolved_scope]
    return context

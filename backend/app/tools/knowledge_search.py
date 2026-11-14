"""知识库与规章检索工具：一个工具按 `scope` 区分集合，`all` 只做一次嵌入并联合重排。"""

from __future__ import annotations

import logging
import re

from langchain_core.tools import tool

from app.services.rag_service import (
    KNOWLEDGE_COLLECTION,
    REGULATIONS_COLLECTION,
    RAGService,
)
from app.tools.arguments import clamp_int, clean_text
from app.utils.context import get_sources_collector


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
async def search_knowledge_base(query: str, scope: str = "all", limit: int = 0) -> str:
    """
    工具作用：检索图书馆规章制度与服务知识库，为回答提供可追溯依据。
    使用条件：读者询问借阅规则、开放时间、办事流程、服务指南或常见问题时调用。特藏与地方文献改用 `search_special_collections`；活动改用 `list_activities`；最新消息改用 `search_latest_news`。
    参数与可选：`query` 为完整的自然语言问题；`scope` 可取 `all`、`regulations` 或 `knowledge`，默认 `all`，表示规章与知识库联合检索。除非读者明确只要某一类信息，否则使用 `all` 检索一次；`limit` 为返回条数，范围 1–20，默认 0 表示按系统配置取条数。
    返回值：返回按相关度排序的资料正文，每条带 `[参考 N]` 编号；没有结果时明确说明。
    失败与边界：游客也可以检索引用，条目正文的完整查看以详情页登录为准；检索服务不可用时如实说明，不编造条文；不要为覆盖两类资料而重复调用同一问题。
    Args:
        query: 检索词
        scope: 检索范围
        limit: 返回条数上限
    """
    query = clean_text(query, max_chars=300)
    if not query:
        return "参数错误：请提供要检索的问题或关键词。"
    limit = clamp_int(limit, default=0, minimum=0, maximum=20)
    resolved_scope = clean_text(scope).lower() or "all"
    collections = _SCOPES.get(resolved_scope)
    if collections is None:
        return "参数错误：`scope` 可取 `all`、`regulations` 或 `knowledge`。"

    # 游客可检索引用，正文完整查看需登录，故工具层对游客不设门。

    # retrieve_multi 是 async：嵌入、Chroma 与重排各走专用线程池，直接 await 即可。
    try:
        result = await RAGService.retrieve_multi(query, collections, rerank_top_k=limit or None)
    except Exception:
        # 一次 Ollama 502 不应该让整轮对话变成错误；交给模型说明检索暂不可用。
        logger.exception("knowledge retrieval failed")
        return "知识库检索暂时不可用，请稍后重试；已有资料仍可继续浏览。"

    if result.get("error"):
        logger.warning("knowledge retrieval unavailable for collections %s", collections)
        return "知识库检索暂时不可用，请稍后重试；已有资料仍可继续浏览。"

    # 引用元数据发布到请求级收集器，由对话端点读取，不塞进返回给模型的字符串。
    context = result.get("context", "")
    collector = get_sources_collector()
    if collector is not None:
        sources = result.get("sources") or []
        assigned = collector.add(sources)
        # 局部编号一次性改写成全局编号，避免多次检索撞号与级联改写。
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

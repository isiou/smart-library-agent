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
from app.tools.arguments import clean_text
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
async def search_knowledge_base(query: str, scope: str = "all") -> str:
    """
    工具作用：检索图书馆规章制度与服务知识库，为回答提供可追溯依据。
    使用条件：读者询问借阅规则、开放时间、办事流程、服务指南或常见问题时调用。特藏与地方文献改用 `search_special_collections`；活动改用 `list_activities`；官网资讯改用 `search_latest_news`。
    参数与可选：`query` 为完整的自然语言问题；`scope` 可取 `all`、`regulations` 或 `knowledge`，默认 `all`，表示规章与知识库联合检索。除非读者明确只要某一类信息，否则使用 `all` 检索一次。
    返回值：返回按相关度排序的资料正文，每条带 `[参考 N]` 编号；没有结果时明确说明。
    失败与边界：仅登录读者可用，游客调用会返回登录引导（不要对游客重复调用本工具）；检索服务不可用时如实说明，不编造条文；不要为覆盖两类资料而重复调用同一问题。
    """
    query = clean_text(query, max_chars=300)
    if not query:
        return "参数错误：请提供要检索的问题或关键词。"
    resolved_scope = clean_text(scope).lower() or "all"
    collections = _SCOPES.get(resolved_scope)
    if collections is None:
        return "scope 参数无效：应为 `all`、`regulations` 或 `knowledge` 之一。"

    # 游客口径（用户裁定，2026-11）：知识库**可以在对话中检索引用**，但正文
    # 直接查看需登录——`GET /knowledge/{id}` 对未登录返回 401，前端把 401 区分为
    # 「该功能需要登录」（`handleUnauthorized` 按本地是否持有过 token 选择文案）。
    # 因此工具层对游客不设门：检索走同一入口，引用来源照常出现在回答里；
    # 规章详情本就公开可读，更不在此限。
    # （判据备忘：脚本/测试直接调用时 `utils/context.py` 约定 `role is None`，
    # 历史上这里曾用 `role == "guest"` 拦截过整段检索，已按上述口径移除。）

    # retrieve_multi 是 async：嵌入与 Chroma 查询在 RAG 线程池执行，重排在独立的
    # 单线程重排池执行（见 app/utils/executors.py），这里直接 await 即可。
    try:
        result = await RAGService.retrieve_multi(query, collections)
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

"""Online book search tool.

Delegates to the configured ``SearchProvider`` — no container required.
Async, so it no longer blocks the event loop (the previous implementation used a
synchronous ``httpx.get`` inside an async agent turn).
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services.search import get_search_provider
from app.services.search.base import SearchProviderError


logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MAX_SNIPPET_CHARS = 300


@tool
async def search_books_online(query: str) -> str:
    """
    用途：在公共互联网补充图书资讯与馆外书目。
    适用场景：馆藏无法满足需求，或用户明确询问新书、网络书评、榜单和馆外资源时使用。
    参数：query 为自然语言检索词，例如“近期出版的科幻小说”。
    边界：结果来自互联网，不代表图书馆馆藏；回答时应说明来源，且不得将网络信息描述为馆内可借。
    """
    provider = get_search_provider()
    if provider is None:
        return (
            "在线搜索服务未启用。请使用馆内图书检索和推荐工具；"
            "管理员可配置 SEARCH_PROVIDER 与对应的 API Key 以开启联网搜索。"
        )

    try:
        results = await provider.search(query, MAX_RESULTS)
    except SearchProviderError as e:
        logger.warning("Online search failed via %s: %s", provider.name, e)
        return str(e)

    if not results:
        return "未在互联网上找到相关图书信息，可以尝试调整关键词重试或使用馆内检索"

    lines = [f"互联网搜索「{query}」的结果："]
    for i, result in enumerate(results, 1):
        snippet = result.snippet
        if len(snippet) > MAX_SNIPPET_CHARS:
            snippet = snippet[:MAX_SNIPPET_CHARS] + "..."
        block = [f"{i}. {result.title}"]
        if snippet:
            block.append(f"   {snippet}")
        if result.url:
            block.append(f"   {result.url}")
        lines.append("\n".join(block))

    return "\n\n".join(lines)


online_search_tool = search_books_online

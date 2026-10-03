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
    借助在线搜索引擎在公共互联网搜索图书信息。
    当用户询问的图书在馆藏系统中搜索不到时，或者用户明确要求了解“最新出版的”、“最近的”、“网上热议的”、“书评推荐”或者全网的外部图书资源时，调用此工具。
    参数 query 为自然语言搜索关键词，例如“2026年出版的热门科幻小说”等。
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

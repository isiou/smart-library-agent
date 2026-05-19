import logging

import httpx
from langchain_core.tools import tool

from app.config import SEARXNG_BASE_URL

logger = logging.getLogger(__name__)

SEARCH_TIMEOUT = 10.0
MAX_RESULTS = 5


@tool
def search_books_online(query: str) -> str:
    """
    借助 SearXNG 引擎在公共互联网搜索图书信息。
    当用户询问的图书在馆藏系统中搜索不到时，或者用户明确要求了解“最新出版的”、“最近的”、“网上热议的”、“书评推荐”或者全网的外部图书资源时，调用此工具。
    参数 query 为自然语言搜索关键词，例如“2026年出版的热门科幻小说”等。
    """
    try:
        resp = httpx.get(
            f"{SEARXNG_BASE_URL}/search",
            params={"q": f"{query}", "format": "json", "language": "zh-CN"},
            timeout=SEARCH_TIMEOUT,
        )
        resp.raise_for_status()
    except httpx.ConnectError:
        logger.warning("SearXNG unreachable at %s", SEARXNG_BASE_URL)
        return "在线搜索服务暂不可用，请使用馆内图书检索和推荐工具"
    except httpx.TimeoutException:
        logger.warning("SearXNG timeout")
        return "在线搜索请求超时，请稍后重试"
    except httpx.HTTPStatusError as e:
        logger.warning("SearXNG HTTP error: %s", e)
        return f"在线搜索出错 (HTTP {e.response.status_code})，请稍后重试"

    data = resp.json()
    results = data.get("results", [])
    if not results:
        return "未在互联网上找到相关图书信息，可以尝试调整关键词重试或使用馆内检索"

    lines = [f"互联网搜索「{query}」的结果："]
    for i, r in enumerate(results[:MAX_RESULTS], 1):
        title = r.get("title", "").strip()
        url = r.get("url", "")
        snippet = r.get("content", "").strip()
        # Trim overly long snippets
        if len(snippet) > 300:
            snippet = snippet[:300] + "..."
        lines.append(f"{i}. {title}\n   {snippet}\n   {url}")

    if len(results) > MAX_RESULTS:
        lines.append(f"（共 {len(results)} 条结果，以上为最相关的前 {MAX_RESULTS} 条）")

    return "\n\n".join(lines)


online_search_tool = search_books_online

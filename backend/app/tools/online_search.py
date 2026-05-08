import logging

import httpx
from langchain_core.tools import tool

from app.config import SEARXNG_BASE_URL

logger = logging.getLogger(__name__)

SEARCH_TIMEOUT = 10.0
MAX_RESULTS = 5


@tool
def search_books_online(query: str) -> str:
    """在线搜索互联网上的图书信息，包括新书推荐、书评、作者介绍、图书榜单等。
    当馆内检索不到用户需要的图书，或用户询问最新出版、热门排行、在线阅读资源时使用。
    参数 query 是自然语言搜索关键词，如 '2026年畅销科幻小说推荐'。"""
    try:
        resp = httpx.get(
            f"{SEARXNG_BASE_URL}/search",
            params={"q": f"{query} 图书", "format": "json", "language": "zh-CN"},
            timeout=SEARCH_TIMEOUT,
        )
        resp.raise_for_status()
    except httpx.ConnectError:
        logger.warning("SearXNG unreachable at %s", SEARXNG_BASE_URL)
        return "在线搜索服务暂不可用（搜索引擎未启动）。请使用馆内图书检索和推荐工具。"
    except httpx.TimeoutException:
        logger.warning("SearXNG timeout")
        return "在线搜索请求超时，请稍后重试。"
    except httpx.HTTPStatusError as e:
        logger.warning("SearXNG HTTP error: %s", e)
        return f"在线搜索出错 (HTTP {e.response.status_code})，请稍后重试。"

    data = resp.json()
    results = data.get("results", [])
    if not results:
        return "未在互联网上找到相关图书信息。可以尝试调整关键词或使用馆内检索。"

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

"""联网搜索工具：把配置好的 Search Provider 结果整理成模型可读文本。"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services.search import get_search_provider
from app.services.search.base import SearchProviderError, SearchResult
from app.utils.context import get_sources_collector


logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MAX_SNIPPET_CHARS = 300
MAX_SUMMARY_CHARS = 800


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _format_result(index: int, result: SearchResult) -> str:
    """单条结果的展示格式；DeepSeek 的 summary / content 在其余 Provider 为空。"""
    lines = [f"{index}. {result.title or '（无标题）'}"]
    meta = " · ".join(part for part in (result.site_name, result.published) if part)
    if meta:
        lines.append(f"   来源：{meta}")
    if result.summary:
        lines.append(f"   摘要：{_truncate(result.summary, MAX_SUMMARY_CHARS)}")
    elif result.snippet:
        lines.append(f"   摘要：{_truncate(result.snippet, MAX_SNIPPET_CHARS)}")
    if result.content:
        lines.append(f"   正文摘录：{result.content}")
    if result.url:
        lines.append(f"   链接：{result.url}")
    return "\n".join(lines)


@tool
async def search_books_online(query: str) -> str:
    """
    用途：在公共互联网补充图书资讯与馆外书目。
    适用场景：馆藏无法满足需求，或用户明确询问新书、网络书评、榜单和馆外资源时使用。
    参数：query 为自然语言检索词，例如“近期出版的科幻小说”；也支持 site:、lang:、
         after:、before: 等常见搜索语法（是否生效取决于后端搜索服务）。
    边界：结果来自互联网，不代表图书馆馆藏；回答时应说明来源，且不得将网络信息描述为馆内可借。
         需要核对网页细节时，可对最相关的结果调用 fetch_web_page。
    """
    query = query.strip()
    if not query:
        return "请提供要搜索的关键词。"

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

    # 网络结果也要进入参考来源；由请求级收集器交给 chat 路由统一发 sources 帧。
    collector = get_sources_collector()
    if collector is not None:
        collector.add(
            [
                {
                    "collection": "web",
                    "title": result.title or "网络资料",
                    "source_url": result.url,
                    "site_name": result.site_name,
                }
                for result in results
                if result.url
            ]
        )

    lines = [f"互联网搜索「{query}」的结果："]
    for i, result in enumerate(results, 1):
        lines.append(_format_result(i, result))
    return "\n\n".join(lines)


online_search_tool = search_books_online

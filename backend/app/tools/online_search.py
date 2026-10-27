"""联网搜索工具：把配置好的 Search Provider 结果整理成模型可读文本。"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services.search import get_search_provider
from app.services.search.base import SearchProviderError, SearchResult
from app.utils.context import get_sources_collector, web_search_blocked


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
    """用途：在公共互联网补充图书资讯与馆外书目。
    适用：馆藏无法满足，或用户明确询问新书、网络书评、榜单与馆外资源。
    不适用：馆内可满足时先用 search_books 或 recommend_books。
    参数：query 为自然语言检索词，也支持 site:、lang:、after:、before: 等语法（取决于后端搜索服务）。
    返回：最多 5 条网络结果，含标题、链接、摘要与 [参考 N] 编号。
    边界：结果不代表馆藏，回答必须说明来源；需要细节时对最相关的 1–2 条调用 fetch_web_page。
    """
    if web_search_blocked():
        return "本轮未开启联网搜索。请使用馆内检索；如需联网，请在输入框开启联网搜索。"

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
    # 编号必须回写到给模型的文本里，否则正文无法标注、面板却有来源。
    refs_by_url: dict[str, int] = {}
    collector = get_sources_collector()
    if collector is not None:
        with_url = [result for result in results if result.url]
        assigned = collector.add(
            [
                {
                    "collection": "web",
                    "title": result.title or "网络资料",
                    "source_url": result.url,
                    "site_name": result.site_name,
                }
                for result in with_url
            ]
        )
        refs_by_url = {result.url: index for result, index in zip(with_url, assigned, strict=False)}

    lines = [f"互联网搜索「{query}」的结果："]
    for i, result in enumerate(results, 1):
        formatted = _format_result(i, result)
        ref = refs_by_url.get(result.url)
        if ref is not None:
            formatted = f"{formatted} [参考 {ref}]"
        lines.append(formatted)
    return "\n\n".join(lines)


online_search_tool = search_books_online

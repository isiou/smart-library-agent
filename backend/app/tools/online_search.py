"""联网搜索工具：把配置好的 Search Provider 结果整理成模型可读文本。"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services.search import get_search_provider
from app.services.search.base import SearchProviderError, SearchResult
from app.tools.arguments import clean_text
from app.utils.context import get_sources_collector, web_search_blocked


logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MAX_SNIPPET_CHARS = 300
MAX_SUMMARY_CHARS = 800


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "……"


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
    工具作用：在公共互联网补充图书资讯与馆外书目。
    使用条件：馆藏无法满足，或读者明确询问新书、网络书评、榜单与馆外资源时调用。馆内可以满足时，优先使用 `search_books` 或 `recommend_books`。
    参数与可选：`query` 为必填自然语言检索词，也可以使用后端搜索服务支持的 `site:`、`lang:`、`after:`、`before:` 等语法。
    返回值：返回最多 5 条网络结果，包含标题、链接、摘要与 `[参考 N]` 编号。结果不代表馆藏，回答必须说明来源。
    失败与边界：需要细节时，对最相关的 1–2 条调用 `fetch_web_page`；搜索服务未启用或失败时如实说明，不编造网络结果。
    """
    if web_search_blocked():
        return "本轮未开启联网搜索。请使用馆内检索；如需联网，请在输入框开启联网搜索。"

    query = clean_text(query, max_chars=200)
    if not query:
        return "参数错误：请提供要搜索的关键词。"

    provider = get_search_provider()
    if provider is None:
        return "在线搜索服务未启用。请使用馆内图书检索和推荐工具；如需联网，请联系管理员开启。"

    try:
        results = await provider.search(query, MAX_RESULTS)
    except SearchProviderError as e:
        logger.warning("Online search failed via %s: %s", provider.name, e)
        return str(e)
    except Exception:
        logger.exception("Online search failed unexpectedly via %s", provider.name)
        return "在线搜索暂时不可用，请稍后重试。"

    if not results:
        return "未在互联网上找到相关图书信息。可以调整关键词重试，或改用馆内检索。"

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

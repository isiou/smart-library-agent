"""联网搜索工具：把配置好的 Search Provider 结果整理成模型可读文本。"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services.search import get_search_provider
from app.services.search.base import SearchProviderError, SearchResult
from app.tools.arguments import clamp_int, clean_text
from app.utils.context import current_question, get_sources_collector, web_search_blocked


logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MAX_SNIPPET_CHARS = 300
MAX_SUMMARY_CHARS = 800


def _truncate(text: str, limit: int) -> str:
    """把文本截断到指定长度并加省略号。"""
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
async def search_web(query: str, limit: int = 5) -> str:
    """
    工具作用：联网搜索公开互联网信息，补充馆藏与规章之外的资料，例如外版新书、网络榜单、馆外书目与最新动态。
    使用条件：本轮已开启联网搜索，且馆内资源（馆藏、规章、特藏）无法满足，或读者明确要求网络信息时调用。馆内可以满足时，优先使用 `search_books`、`recommend_books` 或 `search_knowledge_base`。
    参数与可选：`query` 为必填自然语言检索词，也可以使用后端搜索服务支持的 `site:`、`lang:`、`after:`、`before:` 等语法；`limit` 为返回条数，范围 1–10，默认 5。
    返回值：返回不超过 `limit` 条网络结果，包含标题、来源、摘要、链接与 `[参考 N]` 编号。结果来自公开互联网，不代表馆藏，回答必须说明来源与时效。
    失败与边界：需要某条结果的正文细节时，对最相关的 1–2 条调用 `fetch_web_page`；搜索服务未启用或失败时如实说明，不编造网络结果。
    """
    if web_search_blocked():
        return "本轮未开启联网搜索。请使用馆内检索；如需联网，请在输入框开启联网搜索。"

    query = clean_text(query, max_chars=200)
    if not query:
        return "参数错误：请提供要搜索的关键词。"
    limit = clamp_int(limit, default=MAX_RESULTS, minimum=1, maximum=10)

    provider = get_search_provider()
    if provider is None:
        return "在线搜索服务未启用。请使用馆内图书检索和推荐工具；如需联网，请联系管理员开启。"

    try:
        results = await provider.search(query, limit, ori_question=current_question.get() or query)
    except SearchProviderError as e:
        # 上游错误文本可能带 Provider 的原始 message，不进模型上下文；详情只留日志。
        logger.warning("Online search failed via %s: %s", provider.name, e)
        return "联网搜索服务暂时不可用，请稍后重试。"
    except Exception:
        logger.exception("Online search failed unexpectedly via %s", provider.name)
        return "联网搜索服务暂时不可用，请稍后重试。"

    if not results:
        return "未在互联网上找到相关信息。可以调整关键词重试，或改用馆内检索。"

    # 网络结果同样发布到参考来源收集器，编号必须回写进给模型的文本。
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
                    "site_icon": result.site_icon,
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

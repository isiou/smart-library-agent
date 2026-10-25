"""DeepSeek 官方 Search / Fetch API Provider。

文档见 https://api-docs.deepseek.com/zh-cn/guides/search 。
Search 按 query 返回结构化结果（snippet / summary / 可选 content），
Fetch 抓取单个网页并以 Markdown 返回正文。两者共用 DeepSeek 凭据，
按成功请求次数计费，账号级 QPS 各 5。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.config import (
    DEEPSEEK_FETCH_ENABLED,
    DEEPSEEK_FETCH_TIMEOUT_SECONDS,
    DEEPSEEK_SEARCH_API_KEY,
    DEEPSEEK_SEARCH_BASE_URL,
    DEEPSEEK_SEARCH_CONTENT_MAX_CHARS,
    DEEPSEEK_SEARCH_NEED_CONTENT,
)
from app.services.search.base import (
    SearchProvider,
    SearchProviderError,
    SearchResult,
    build_results,
    request_json,
)


logger = logging.getLogger(__name__)

# Search API 的 query 上限（Unicode 字符）。
MAX_QUERY_CHARS = 128
# Search API 的 count 上限。
MAX_COUNT = 50
# Fetch API 的 URL 长度上限。
MAX_URL_CHARS = 8192


def _text(value: Any) -> str:
    """把 API 字段安全地转成去除首尾空白的字符串。"""
    return value.strip() if isinstance(value, str) else ""


def _clip(text: str, limit: int) -> str:
    """截断长正文并留下可读标记；避免整页内容撑大上下文。"""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…（内容已截断）"


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {DEEPSEEK_SEARCH_API_KEY}",
        "Content-Type": "application/json",
    }


def _normalize_query(query: str) -> str:
    """校验并收敛 Search API 的 query；超长时截断而不是让 API 返回 400。"""
    value = query.strip()
    if not value:
        raise SearchProviderError("检索词不能为空")
    if len(value) > MAX_QUERY_CHARS:
        logger.warning(
            "deepseek search query truncated from %d to %d chars",
            len(value),
            MAX_QUERY_CHARS,
        )
        value = value[:MAX_QUERY_CHARS]
    return value


def _map_item(item: dict[str, Any]) -> SearchResult:
    """映射单条 Search 结果；非字符串字段降级为空串。"""
    return SearchResult(
        title=_text(item.get("title")),
        url=_text(item.get("url")),
        snippet=_text(item.get("snippet")),
        published=_text(item.get("date")),
        summary=_text(item.get("summary")),
        content=_clip(_text(item.get("content")), DEEPSEEK_SEARCH_CONTENT_MAX_CHARS),
        site_name=_text(item.get("site_name")),
    )


class DeepSeekSearchProvider(SearchProvider):
    """DeepSeek 官方 Search API。"""

    name = "deepseek"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(DEEPSEEK_SEARCH_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        return (
            "在线搜索未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY），"
            "并设 SEARCH_PROVIDER=deepseek。文档 "
            "https://api-docs.deepseek.com/zh-cn/guides/search"
        )

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        payload = {
            "query": _normalize_query(query),
            "count": max(1, min(limit, MAX_COUNT)),
            "need_content": DEEPSEEK_SEARCH_NEED_CONTENT,
        }
        body = await request_json(
            f"{DEEPSEEK_SEARCH_BASE_URL}/v1/tools/search",
            json_body=payload,
            headers=_headers(),
        )
        entries = body.get("results") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            logger.warning("deepseek search payload has no usable results array; degrading to empty")
            entries = []
        return build_results(entries, _map_item, limit)


@dataclass(slots=True)
class FetchedPage:
    """Fetch API 返回的单个网页。"""

    title: str
    content: str


def validate_fetch_url(url: str) -> str:
    """校验 Fetch 的 URL 形状；真正的网络安全策略由 DeepSeek 服务端执行。"""
    value = (url or "").strip()
    if not value:
        raise ValueError("请提供要抓取的网页链接")
    if len(value) > MAX_URL_CHARS:
        raise ValueError("网页链接过长")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("只支持 http/https 网页链接")
    if not parsed.hostname:
        raise ValueError("网页链接缺少主机名")
    if parsed.username or parsed.password:
        raise ValueError("网页链接不能包含用户名或密码")
    return value


def is_fetch_configured() -> bool:
    """Fetch 是否已启用且凭据齐备。"""
    return bool(DEEPSEEK_FETCH_ENABLED and DEEPSEEK_SEARCH_API_KEY)


def fetch_configuration_hint() -> str:
    """未配置时给管理员的可操作提示。"""
    if not DEEPSEEK_FETCH_ENABLED:
        return "网页抓取已关闭（DEEPSEEK_FETCH_ENABLED=0）。"
    return "网页抓取未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY）。"


async def fetch_page(url: str) -> FetchedPage:
    """调用 DeepSeek Fetch API 抓取单页，返回标题与 Markdown 正文。"""
    if not is_fetch_configured():
        raise SearchProviderError(fetch_configuration_hint())
    value = validate_fetch_url(url)
    body = await request_json(
        f"{DEEPSEEK_SEARCH_BASE_URL}/v1/tools/fetch",
        json_body={"url": value},
        headers=_headers(),
        timeout=DEEPSEEK_FETCH_TIMEOUT_SECONDS,
    )
    if not isinstance(body, dict):
        logger.warning("deepseek fetch payload is not an object; degrading to empty page")
        return FetchedPage(title="", content="")
    return FetchedPage(
        title=_text(body.get("title")),
        content=_text(body.get("content")),
    )

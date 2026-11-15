"""DeepSeek 官方 Search / Fetch API Provider（`DEEPSEEK_WEB_SEARCH_MODE=api`）。

客户端直接调用 `POST /v1/tools/search` 与 `POST /v1/tools/fetch`。
另一种实现 `server` 由模型在 Responses 请求里声明服务端联网工具，
见 `app/services/deepseek/server_web_tools.py`。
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
from app.services.deepseek.endpoints import auth_headers, tools_endpoint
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


def _float(value: Any) -> float:
    """把数值字段安全转成 float；非数值降级为 0.0。"""
    if isinstance(value, bool):
        return 0.0
    return float(value) if isinstance(value, (int, float)) else 0.0


def _int(value: Any) -> int:
    """把整数字段安全转成 int；非整数降级为 -1（未知）。"""
    if isinstance(value, bool):
        return -1
    return value if isinstance(value, int) else -1


def _clip(text: str, limit: int) -> str:
    """截断长正文并留下可读标记；避免整页内容撑大上下文。"""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…（内容已截断）"


def _headers() -> dict[str, str]:
    return auth_headers(DEEPSEEK_SEARCH_API_KEY)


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
    """映射单条 Search 结果；非字符串字段降级为空串，数值字段非法时降级为 0.0 / -1。"""
    return SearchResult(
        title=_text(item.get("title")),
        url=_text(item.get("url")),
        snippet=_text(item.get("snippet")),
        published=_text(item.get("date")),
        summary=_text(item.get("summary")),
        content=_clip(_text(item.get("content")), DEEPSEEK_SEARCH_CONTENT_MAX_CHARS),
        site_name=_text(item.get("site_name")),
        site_icon=_text(item.get("site_icon")),
        rerank_score=_float(item.get("rerank_score")),
        authority=_int(item.get("authority")),
    )


class DeepSeekSearchProvider(SearchProvider):
    """DeepSeek 官方 Search API。"""

    name = "deepseek"

    @classmethod
    def is_configured(cls) -> bool:
        """DeepSeek 搜索 API Key 已配置时返回 True。"""
        return bool(DEEPSEEK_SEARCH_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        """未配置时展示给管理员的提示。"""
        return (
            "在线搜索未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY），"
            "并设 SEARCH_PROVIDER=deepseek。文档 "
            "https://api-docs.deepseek.com/zh-cn/guides/search"
        )

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行 DeepSeek 搜索，畸形响应降级为空结果。

        Args:
            query: 检索词。
            limit: 最多返回的结果条数。
            ori_question: 触发搜索的用户原始问题，非空时随请求发送。
        """
        payload = {
            "query": _normalize_query(query),
            "count": max(1, min(limit, MAX_COUNT)),
            "need_content": DEEPSEEK_SEARCH_NEED_CONTENT,
        }
        question = (ori_question or "").strip()[:MAX_QUERY_CHARS]
        if question:
            payload["ori_question"] = question
        body = await request_json(
            tools_endpoint(DEEPSEEK_SEARCH_BASE_URL, "search"),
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
    """校验 Fetch 的 URL 形状；真正的网络安全策略由 DeepSeek 服务端执行。

    Args:
        url: 待校验的网页链接。

    Raises:
        ValueError: 链接为空、过长、协议非 http/https、缺主机名或含凭据。
    """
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
    """未配置时给管理员的可操作提示；只进日志与管理端，不给模型。"""
    if not DEEPSEEK_FETCH_ENABLED:
        return "网页抓取已关闭（DEEPSEEK_FETCH_ENABLED=0）。"
    return "网页抓取未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY）。"


def fetch_unavailable_message() -> str:
    """未启用/未配置时返回给模型的固定文案，不携带配置项名。"""
    if not DEEPSEEK_FETCH_ENABLED:
        return "网页抓取服务已关闭，请改用馆内资料回答。"
    return "网页抓取服务未配置，请改用馆内资料回答。"


async def fetch_page(url: str) -> FetchedPage:
    """调用 DeepSeek Fetch API 抓取单页，返回标题与 Markdown 正文。

    Args:
        url: 待抓取的网页链接。

    Raises:
        SearchProviderError: 抓取未启用或未配置。
        ValueError: 链接形状不合法。
    """
    if not is_fetch_configured():
        logger.warning("deepseek fetch unavailable: %s", fetch_configuration_hint())
        raise SearchProviderError(fetch_unavailable_message())
    value = validate_fetch_url(url)
    body = await request_json(
        tools_endpoint(DEEPSEEK_SEARCH_BASE_URL, "fetch"),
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

"""DeepSeek 官方 Search 与 Fetch API Provider"""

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

# Search API 查询字符上限
MAX_QUERY_CHARS = 128
# Search API 结果数上限
MAX_COUNT = 50
# Fetch API 地址长度上限
MAX_URL_CHARS = 8192


def _text(value: Any) -> str:
    """将 API 字段转为去空白字符串"""
    return value.strip() if isinstance(value, str) else ""


def _float(value: Any) -> float:
    """将数值字段转为浮点数"""
    if isinstance(value, bool):
        return 0.0
    return float(value) if isinstance(value, (int, float)) else 0.0


def _int(value: Any) -> int:
    """将整数字段转为整数"""
    if isinstance(value, bool):
        return -1
    return value if isinstance(value, int) else -1


def _clip(text: str, limit: int) -> str:
    """截断长正文并保留可读标记"""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…（内容已截断）"


def _headers() -> dict[str, str]:
    """请求头信息"""
    return auth_headers(DEEPSEEK_SEARCH_API_KEY)


def _normalize_query(query: str) -> str:
    """校验并截断搜索查询"""
    value = query.strip()
    if not value:
        raise SearchProviderError("检索词不能为空")
    if len(value) > MAX_QUERY_CHARS:
        logger.warning(
            "DeepSeek 检索词由 %d 字符截断至 %d",
            len(value),
            MAX_QUERY_CHARS,
        )
        value = value[:MAX_QUERY_CHARS]
    return value


def _map_item(item: dict[str, Any]) -> SearchResult:
    """映射单条搜索结果"""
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
    """DeepSeek 官方搜索接口"""

    name = "deepseek"

    @classmethod
    def is_configured(cls) -> bool:
        """判断搜索 API Key 是否已配置

        Returns:
            布尔结果
        """
        return bool(DEEPSEEK_SEARCH_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return (
            "在线搜索未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY），"
            "并设 SEARCH_PROVIDER=deepseek。文档 "
            "https://api-docs.deepseek.com/zh-cn/guides/search"
        )

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行 DeepSeek 搜索

        Args:
            query: 检索词
            limit: 最大返回条数
            ori_question: 用户原始问题

        Returns:
            处理结果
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
            logger.warning("DeepSeek 检索响应缺少有效的 results 数组，按空结果处理")
            entries = []
        return build_results(entries, _map_item, limit)


@dataclass(slots=True)
class FetchedPage:
    """Fetch API 返回的网页对象"""

    title: str
    content: str


def validate_fetch_url(url: str) -> str:
    """校验抓取链接形状

    Args:
        url: 待抓取链接

    Raises:
        ValueError: 链接形状不合法

    Returns:
        文本结果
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
    """判断 Fetch 是否已启用且凭据齐备

    Returns:
        布尔结果
    """
    return bool(DEEPSEEK_FETCH_ENABLED and DEEPSEEK_SEARCH_API_KEY)


def fetch_configuration_hint() -> str:
    """返回未配置时的管理员提示

    Returns:
        文本结果
    """
    if not DEEPSEEK_FETCH_ENABLED:
        return "网页抓取已关闭（DEEPSEEK_FETCH_ENABLED=0）。"
    return "网页抓取未配置：请设置 DEEPSEEK_API_KEY（或 DEEPSEEK_SEARCH_API_KEY）。"


def fetch_unavailable_message() -> str:
    """返回未启用时的固定模型文案

    Returns:
        文本结果
    """
    if not DEEPSEEK_FETCH_ENABLED:
        return "网页抓取服务已关闭，请改用馆内资料回答。"
    return "网页抓取服务未配置，请改用馆内资料回答。"


async def fetch_page(url: str) -> FetchedPage:
    """抓取单页并返回标题与正文

    Args:
        url: 待抓取链接

    Raises:
        SearchProviderError: 未启用或未配置
        ValueError: 链接形状不合法

    Returns:
        处理结果
    """
    if not is_fetch_configured():
        logger.warning("DeepSeek 网页抓取不可用：%s", fetch_configuration_hint())
        raise SearchProviderError(fetch_unavailable_message())
    value = validate_fetch_url(url)
    body = await request_json(
        tools_endpoint(DEEPSEEK_SEARCH_BASE_URL, "fetch"),
        json_body={"url": value},
        headers=_headers(),
        timeout=DEEPSEEK_FETCH_TIMEOUT_SECONDS,
    )
    if not isinstance(body, dict):
        logger.warning("DeepSeek 抓取响应不是对象，按空页面处理")
        return FetchedPage(title="", content="")
    return FetchedPage(
        title=_text(body.get("title")),
        content=_text(body.get("content")),
    )

"""SearXNG 联网搜索 Provider（可选）。"""

from __future__ import annotations

import logging
from typing import Any

from app.config import SEARXNG_BASE_URL
from app.services.search.base import (
    SearchProvider,
    SearchResult,
    build_results,
    request_json,
)


logger = logging.getLogger(__name__)


def _map_item(item: dict[str, Any]) -> SearchResult:
    """映射单条结果。"""
    return SearchResult(
        title=(item.get("title") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("content") or "").strip(),
        published=(item.get("publishedDate") or "").strip(),
    )


class SearxngSearchProvider(SearchProvider):
    """基于自建 SearXNG 实例的搜索 Provider。"""

    name = "searxng"

    @classmethod
    def is_configured(cls) -> bool:
        """SearXNG 地址已配置时返回 True。"""
        return bool(SEARXNG_BASE_URL)

    @classmethod
    def configuration_hint(cls) -> str:
        """未配置时展示给管理员的提示。"""
        return "在线搜索未配置：SearXNG 需要可访问的 SEARXNG_BASE_URL。"

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行 SearXNG 搜索，畸形响应降级为空结果。

        Args:
            query: 检索词。
            limit: 最多返回的结果条数。
        """
        body = await request_json(
            f"{SEARXNG_BASE_URL}/search",
            method="GET",
            params={"q": query, "format": "json", "language": "zh-CN"},
        )

        # `results` 可能是 null 或非数组，判类型后降级为空结果，不抛异常。
        entries = body.get("results") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            logger.warning("searxng payload has no usable results array; degrading to empty")
            entries = []
        return build_results(entries, _map_item, limit)

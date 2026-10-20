"""SearXNG 联网搜索 Provider（可选）。

只服务已经自行运行 SearXNG 实例的部署；它不是必需项，
未配置 `SEARXNG_BASE_URL` 时由工厂返回 None。
"""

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
    name = "searxng"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(SEARXNG_BASE_URL)

    @classmethod
    def configuration_hint(cls) -> str:
        return "在线搜索未配置：SearXNG 需要可访问的 SEARXNG_BASE_URL。"

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        body = await request_json(
            f"{SEARXNG_BASE_URL}/search",
            method="GET",
            params={"q": query, "format": "json", "language": "zh-CN"},
        )

        # `results` 可能是显式 null 或非数组：判类型再降级，不能直接交给
        # build_results（对 None 迭代会抛 TypeError，逃出「降级不抛异常」的约定）。
        entries = body.get("results") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            logger.warning("searxng payload has no usable results array; degrading to empty")
            entries = []
        return build_results(entries, _map_item, limit)

"""SearXNG 联网搜索 Provider"""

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
    """映射单条搜索结果"""
    return SearchResult(
        title=(item.get("title") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("content") or "").strip(),
        published=(item.get("publishedDate") or "").strip(),
    )


class SearxngSearchProvider(SearchProvider):
    """基于自建 SearXNG 的搜索 Provider"""

    name = "searxng"

    @classmethod
    def is_configured(cls) -> bool:
        """判断 SearXNG 地址是否已配置

        Returns:
            布尔结果
        """
        return bool(SEARXNG_BASE_URL)

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return "在线搜索未配置：SearXNG 需要可访问的 SEARXNG_BASE_URL。"

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行 SearXNG 搜索

        Args:
            query: 检索词
            limit: 最大返回条数
            ori_question: 文本结果

        Returns:
            处理结果
        """
        body = await request_json(
            f"{SEARXNG_BASE_URL}/search",
            method="GET",
            params={"q": query, "format": "json", "language": "zh-CN"},
        )

        # 校验结果集形态，畸形响应降级为空结果
        entries = body.get("results") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            logger.warning("SearXNG 响应缺少有效的 results 数组，按空结果处理")
            entries = []
        return build_results(entries, _map_item, limit)

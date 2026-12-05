"""博查 Web Search Provider"""

from __future__ import annotations

import logging
from typing import Any

from app.config import BOCHA_API_KEY, BOCHA_BASE_URL
from app.services.search.base import (
    SearchProvider,
    SearchProviderError,
    SearchResult,
    build_results,
    request_json,
)


logger = logging.getLogger(__name__)


def _map_item(item: dict[str, Any]) -> SearchResult:
    """映射单条搜索结果"""
    return SearchResult(
        title=(item.get("name") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("summary") or item.get("snippet") or item.get("content") or "").strip(),
        published=(item.get("datePublished") or "").strip(),
    )


class BochaSearchProvider(SearchProvider):
    """基于博查的搜索 Provider"""

    name = "bocha"

    @classmethod
    def is_configured(cls) -> bool:
        """判断博查 API Key 是否已配置

        Returns:
            布尔结果
        """
        return bool(BOCHA_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return "在线搜索未配置：请设置 BOCHA_API_KEY（博查搜索 API Key）。注册地址 https://open.bochaai.com/"

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行博查网页搜索

        Args:
            query: 检索词
            limit: 最大返回条数
            ori_question: 文本结果

        Returns:
            处理结果

        Raises:
            SearchProviderError: 异常情形
        """
        payload = {
            "query": query,
            "summary": True,
            "count": max(1, min(limit, 20)),
        }
        body = await request_json(
            f"{BOCHA_BASE_URL}/v1/web-search",
            json_body=payload,
            headers={
                "Authorization": f"Bearer {BOCHA_API_KEY}",
                "Content-Type": "application/json",
            },
        )

        if not isinstance(body, dict):
            body = {}

        code = body.get("code")
        if code not in (None, 200):
            msg = body.get("msg") or body.get("message") or "unknown error"
            raise SearchProviderError(f"在线搜索返回错误 (code={code}): {msg}")

        # 逐层校验响应形态，畸形响应降级为空结果
        data = body.get("data") or body
        pages = data.get("webPages") if isinstance(data, dict) else None
        entries = pages.get("value") if isinstance(pages, dict) else None
        if not isinstance(entries, list):
            logger.warning("博查响应缺少有效的 webPages.value，按空结果处理")
            entries = []
        return build_results(entries, _map_item, limit)

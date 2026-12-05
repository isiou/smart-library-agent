"""百度千帆 AI 搜索 Provider"""

from __future__ import annotations

import logging
from typing import Any

from app.config import BAIDU_API_KEY, BAIDU_SEARCH_URL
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
        title=(item.get("title") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("content") or item.get("summary") or "").strip(),
        published=(item.get("date") or "").strip(),
    )


class BaiduSearchProvider(SearchProvider):
    """基于百度千帆的搜索 Provider"""

    name = "baidu"

    @classmethod
    def is_configured(cls) -> bool:
        """判断百度 API Key 是否已配置

        Returns:
            布尔结果
        """
        return bool(BAIDU_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return "在线搜索未配置：请设置 BAIDU_API_KEY（百度智能云千帆 API Key，免费额度 100 次/天）。"

    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行百度网页搜索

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
            "messages": [{"role": "user", "content": query}],
            "search_source": "baidu_search_v2",
            "resource_type_filter": [{"type": "web", "top_k": max(1, min(limit, 20))}],
        }
        body = await request_json(
            BAIDU_SEARCH_URL,
            json_body=payload,
            headers={
                "Authorization": f"Bearer {BAIDU_API_KEY}",
                "Content-Type": "application/json",
            },
        )

        # 期望响应结构样例
        references = body.get("references") if isinstance(body, dict) else None
        if references is None:
            # 部分错误响应把原因放在 message 字段
            message = ""
            if isinstance(body, dict):
                message = str(body.get("message") or body.get("error_msg") or "")
            raise SearchProviderError(f"在线搜索返回错误{': ' + message if message else ''}")

        # 仅 references 为 null 视为错误响应
        if not isinstance(references, list):
            logger.warning("百度响应缺少有效的 references 数组，按空结果处理")
            references = []

        return build_results(references, _map_item, limit)

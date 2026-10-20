"""百度智能云千帆 AI 搜索 Provider。

选用它是因为国内方案里免费额度最高（100 次/天）。
走千帆 v2 的 `ai_search/web_search` 端点，单个 Bearer API Key 即可。

文档见 https://cloud.baidu.com/doc/qianfan/ 。
"""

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
    """映射单条结果。"""
    return SearchResult(
        title=(item.get("title") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("content") or item.get("summary") or "").strip(),
        published=(item.get("date") or "").strip(),
    )


class BaiduSearchProvider(SearchProvider):
    name = "baidu"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(BAIDU_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        return "在线搜索未配置：请设置 BAIDU_API_KEY（百度智能云千帆 API Key，免费额度 100 次/天）。"

    async def search(self, query: str, limit: int) -> list[SearchResult]:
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

        # 期望结构：{"references": [{"title","url","content","date"}, …]}
        references = body.get("references") if isinstance(body, dict) else None
        if references is None:
            # 部分错误响应把原因放在 "message"/"error_msg" 里。
            message = ""
            if isinstance(body, dict):
                message = str(body.get("message") or body.get("error_msg") or "")
            raise SearchProviderError(f"在线搜索返回错误{': ' + message if message else ''}")

        # references 为 None 才是错误响应；非数组的畸形成功响应降级成空结果。
        if not isinstance(references, list):
            logger.warning("baidu payload has no usable references array; degrading to empty")
            references = []

        return build_results(references, _map_item, limit)

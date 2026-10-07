"""博查 Web Search Provider（默认）。

文档：https://open.bochaai.com/ —— 国内可直连、无需代理，
响应已按 LLM 消费的形态组织（``webPages.value[]``，含
name / url / snippet / summary / datePublished）。
"""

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
    """映射单条结果；``summary`` 是更长的模型生成摘要，存在时优先。"""
    return SearchResult(
        title=(item.get("name") or "").strip(),
        url=(item.get("url") or "").strip(),
        snippet=(item.get("summary") or item.get("snippet") or item.get("content") or "").strip(),
        published=(item.get("datePublished") or "").strip(),
    )


class BochaSearchProvider(SearchProvider):
    name = "bocha"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(BOCHA_API_KEY)

    @classmethod
    def configuration_hint(cls) -> str:
        return "在线搜索未配置：请设置 BOCHA_API_KEY（博查搜索 API Key）。注册地址 https://open.bochaai.com/"

    async def search(self, query: str, limit: int) -> list[SearchResult]:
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

        # 载荷被包在 {"code":…, "data": {…}} 里；两种形态都要兼容。
        # `data` 可能是显式 null，所以 `or body` 兜底；再往下逐层判类型，
        # 否则一个畸形但 HTTP 200 的响应会抛 AttributeError 逃出降级约定。
        data = body.get("data") or body
        pages = data.get("webPages") if isinstance(data, dict) else None
        entries = pages.get("value") if isinstance(pages, dict) else None
        if not isinstance(entries, list):
            logger.warning("bocha payload has no usable webPages.value; degrading to empty")
            entries = []
        return build_results(entries, _map_item, limit)

"""Baidu Qianfan AI Search provider.

Chosen because its free tier is the largest among domestic options
(100 calls/day). Uses the Qianfan v2 ``ai_search/web_search`` endpoint with a
single bearer API key.

Docs: https://cloud.baidu.com/doc/qianfan/
"""

from __future__ import annotations

import logging

import httpx

from app.config import BAIDU_API_KEY, BAIDU_SEARCH_URL, SEARCH_TIMEOUT
from app.services.search.base import (
    SearchProvider,
    SearchProviderError,
    SearchResult,
)


logger = logging.getLogger(__name__)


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
        headers = {
            "Authorization": f"Bearer {BAIDU_API_KEY}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
                response = await client.post(BAIDU_SEARCH_URL, json=payload, headers=headers)
                response.raise_for_status()
                body = response.json()
        except httpx.TimeoutException as e:
            raise SearchProviderError("在线搜索请求超时，请稍后重试") from e
        except httpx.HTTPStatusError as e:
            raise SearchProviderError(f"在线搜索出错 (HTTP {e.response.status_code})，请稍后重试") from e
        except httpx.HTTPError as e:
            raise SearchProviderError("在线搜索服务暂不可用，请使用馆内图书检索和推荐工具") from e
        except ValueError as e:
            raise SearchProviderError("在线搜索返回了无法解析的内容") from e

        # Expected shape: {"references": [{"title","url","content","date"}, ...]}
        references = body.get("references") if isinstance(body, dict) else None
        if references is None:
            # Some error envelopes put a message under "message"/"error_msg".
            message = ""
            if isinstance(body, dict):
                message = str(body.get("message") or body.get("error_msg") or "")
            raise SearchProviderError(f"在线搜索返回错误{': ' + message if message else ''}")

        results: list[SearchResult] = []
        for item in references:
            if not isinstance(item, dict):
                continue
            results.append(
                SearchResult(
                    title=(item.get("title") or "").strip(),
                    url=(item.get("url") or "").strip(),
                    snippet=(item.get("content") or item.get("summary") or "").strip(),
                    published=(item.get("date") or "").strip(),
                )
            )
            if len(results) >= limit:
                break
        return results

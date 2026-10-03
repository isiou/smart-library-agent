"""SearXNG provider.

Kept as an optional backend for anyone already running a SearXNG instance.
It is no longer required — the previous implementation hard-depended on this to
the point that online search could not work without a Docker container.
"""

from __future__ import annotations

import logging

import httpx

from app.config import SEARCH_TIMEOUT, SEARXNG_BASE_URL
from app.services.search.base import (
    SearchProvider,
    SearchProviderError,
    SearchResult,
)


logger = logging.getLogger(__name__)


class SearxngSearchProvider(SearchProvider):
    name = "searxng"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(SEARXNG_BASE_URL)

    @classmethod
    def configuration_hint(cls) -> str:
        return "在线搜索未配置：SearXNG 需要可访问的 SEARXNG_BASE_URL。"

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        try:
            async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
                response = await client.get(
                    f"{SEARXNG_BASE_URL}/search",
                    params={"q": query, "format": "json", "language": "zh-CN"},
                )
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

        results: list[SearchResult] = []
        for item in body.get("results", []) if isinstance(body, dict) else []:
            if not isinstance(item, dict):
                continue
            results.append(
                SearchResult(
                    title=(item.get("title") or "").strip(),
                    url=(item.get("url") or "").strip(),
                    snippet=(item.get("content") or "").strip(),
                    published=(item.get("publishedDate") or "").strip(),
                )
            )
            if len(results) >= limit:
                break
        return results

"""Bocha Web Search API provider (default).

Docs: https://open.bochaai.com/  — domestic, no proxy needed, and the response is
already shaped for LLM consumption (``webPages.value[]`` with title/url/snippet/
summary/datePublished).
"""

from __future__ import annotations

import logging

import httpx

from app.config import BOCHA_API_KEY, BOCHA_BASE_URL, SEARCH_TIMEOUT
from app.services.search.base import (
    SearchProvider,
    SearchProviderError,
    SearchResult,
)


logger = logging.getLogger(__name__)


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
        headers = {
            "Authorization": f"Bearer {BOCHA_API_KEY}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
                response = await client.post(
                    f"{BOCHA_BASE_URL}/v1/web-search",
                    json=payload,
                    headers=headers,
                )
                response.raise_for_status()
                body = response.json()
        except httpx.TimeoutException as e:
            raise SearchProviderError("在线搜索请求超时，请稍后重试") from e
        except httpx.HTTPStatusError as e:
            raise SearchProviderError(f"在线搜索出错 (HTTP {e.response.status_code})，请稍后重试") from e
        except httpx.HTTPError as e:
            raise SearchProviderError("在线搜索服务暂不可用，请使用馆内图书检索和推荐工具") from e
        except ValueError as e:  # non-JSON body
            raise SearchProviderError("在线搜索返回了无法解析的内容") from e

        # The API wraps the payload in {"code":..., "data": {...}}; tolerate both.
        data = body.get("data", body) if isinstance(body, dict) else {}

        code = body.get("code") if isinstance(body, dict) else None
        if code not in (None, 200):
            msg = body.get("msg") or body.get("message") or "unknown error"
            raise SearchProviderError(f"在线搜索返回错误 (code={code}): {msg}")

        entries = (data.get("webPages") or {}).get("value") or []
        results: list[SearchResult] = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            # `summary` is a longer model-generated digest; prefer it when present.
            snippet = (item.get("summary") or item.get("snippet") or item.get("content") or "").strip()
            results.append(
                SearchResult(
                    title=(item.get("name") or "").strip(),
                    url=(item.get("url") or "").strip(),
                    snippet=snippet,
                    published=(item.get("datePublished") or "").strip(),
                )
            )
            if len(results) >= limit:
                break
        return results

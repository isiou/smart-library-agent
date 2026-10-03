"""Search provider tests — response mapping and configuration gating.

Uses httpx.MockTransport so nothing touches the network.
"""

import httpx
import pytest

import app.services.search.baidu as baidu_mod
import app.services.search.bocha as bocha_mod
import app.services.search.searxng as searxng_mod
from app.services.search.base import SearchProviderError
from app.services.search.factory import get_search_provider


class TestBocha:
    @pytest.mark.asyncio
    async def test_maps_wrapped_data_envelope(self, mock_httpx):
        def handler(request):
            assert request.headers["Authorization"].startswith("Bearer ")
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "webPages": {
                            "value": [
                                {
                                    "name": "《三体》",
                                    "url": "https://example.com/santi",
                                    "summary": "刘慈欣科幻代表作",
                                    "datePublished": "2008-01-01",
                                }
                            ]
                        }
                    },
                },
            )

        mock_httpx(handler)
        provider = bocha_mod.BochaSearchProvider()
        results = await provider.search("三体", 5)

        assert len(results) == 1
        assert results[0].title == "《三体》"
        assert results[0].snippet == "刘慈欣科幻代表作"
        assert results[0].published == "2008-01-01"

    @pytest.mark.asyncio
    async def test_maps_unwrapped_envelope(self, mock_httpx):
        def handler(request):
            return httpx.Response(
                200,
                json={
                    "_type": "SearchResponse",
                    "webPages": {"value": [{"name": "T", "url": "u", "snippet": "s"}]},
                },
            )

        mock_httpx(handler)
        results = await bocha_mod.BochaSearchProvider().search("q", 5)
        assert results[0].snippet == "s"  # falls back to `snippet`

    @pytest.mark.asyncio
    async def test_respects_limit(self, mock_httpx):
        def handler(request):
            return httpx.Response(
                200,
                json={"data": {"webPages": {"value": [{"name": f"t{i}", "url": "u"} for i in range(10)]}}},
            )

        mock_httpx(handler)
        assert len(await bocha_mod.BochaSearchProvider().search("q", 3)) == 3

    @pytest.mark.asyncio
    async def test_error_code_raises(self, mock_httpx):
        mock_httpx(lambda request: httpx.Response(200, json={"code": 403, "msg": "bad key"}))
        with pytest.raises(SearchProviderError, match="bad key"):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    @pytest.mark.asyncio
    async def test_http_error_raises(self, mock_httpx):
        mock_httpx(lambda request: httpx.Response(500, text="boom"))
        with pytest.raises(SearchProviderError):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    @pytest.mark.asyncio
    async def test_timeout_raises(self, mock_httpx):
        def handler(request):
            raise httpx.TimeoutException("slow")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="超时"):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    def test_configuration_gated_on_api_key(self, monkeypatch):
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "")
        assert bocha_mod.BochaSearchProvider.is_configured() is False
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "k")
        assert bocha_mod.BochaSearchProvider.is_configured() is True


class TestBaidu:
    @pytest.mark.asyncio
    async def test_maps_references(self, mock_httpx, monkeypatch):
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")

        def handler(request):
            assert request.headers["Authorization"] == "Bearer k"
            return httpx.Response(
                200,
                json={
                    "references": [
                        {
                            "title": "热门科幻",
                            "url": "https://example.com",
                            "content": "摘要",
                            "date": "2026-01-02",
                        }
                    ]
                },
            )

        mock_httpx(handler)
        results = await baidu_mod.BaiduSearchProvider().search("科幻", 5)
        assert results[0].title == "热门科幻"
        assert results[0].published == "2026-01-02"

    @pytest.mark.asyncio
    async def test_missing_references_raises(self, mock_httpx, monkeypatch):
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")
        mock_httpx(lambda request: httpx.Response(200, json={"message": "quota exceeded"}))
        with pytest.raises(SearchProviderError, match="quota exceeded"):
            await baidu_mod.BaiduSearchProvider().search("q", 5)

    def test_configuration_gated_on_api_key(self, monkeypatch):
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "")
        assert baidu_mod.BaiduSearchProvider.is_configured() is False
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")
        assert baidu_mod.BaiduSearchProvider.is_configured() is True


class TestSearxng:
    @pytest.mark.asyncio
    async def test_maps_results(self, mock_httpx):
        def handler(request):
            assert request.url.params["format"] == "json"
            return httpx.Response(
                200,
                json={"results": [{"title": "T", "url": "u", "content": "c", "publishedDate": "d"}]},
            )

        mock_httpx(handler)
        results = await searxng_mod.SearxngSearchProvider().search("q", 5)
        assert (results[0].title, results[0].published) == ("T", "d")

    @pytest.mark.asyncio
    async def test_connection_error_raises(self, mock_httpx):
        def handler(request):
            raise httpx.ConnectError("refused")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="暂不可用"):
            await searxng_mod.SearxngSearchProvider().search("q", 5)


class TestFactory:
    def test_none_disables_search(self, monkeypatch):
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "none")
        assert get_search_provider() is None

    def test_unknown_provider_returns_none(self, monkeypatch):
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bogus")
        assert get_search_provider() is None

    def test_unconfigured_provider_returns_none(self, monkeypatch):
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bocha")
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "")
        assert get_search_provider() is None

    def test_configured_provider_returned(self, monkeypatch):
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bocha")
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "k")
        provider = get_search_provider()
        assert provider is not None and provider.name == "bocha"


class TestToolIntegration:
    @pytest.mark.asyncio
    async def test_tool_reports_when_unconfigured(self, monkeypatch):
        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: None)
        from app.tools.online_search import search_books_online

        # .ainvoke is how the agent calls an async @tool
        message = await search_books_online.ainvoke({"query": "三体"})
        assert "未启用" in message

    @pytest.mark.asyncio
    async def test_tool_formats_results(self, monkeypatch):
        class FakeProvider:
            name = "fake"

            async def search(self, query, limit):
                from app.services.search.base import SearchResult

                return [SearchResult(title="《三体》", url="https://x", snippet="s")]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_books_online

        out = await search_books_online.ainvoke({"query": "三体"})
        assert "《三体》" in out and "https://x" in out

    @pytest.mark.asyncio
    async def test_tool_returns_provider_error_text(self, monkeypatch):
        class FailingProvider:
            name = "fake"

            async def search(self, query, limit):
                raise SearchProviderError("在线搜索请求超时，请稍后重试")

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FailingProvider())
        from app.tools.online_search import search_books_online

        out = await search_books_online.ainvoke({"query": "x"})
        assert "超时" in out

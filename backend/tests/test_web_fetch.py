"""网页抓取工具与 DeepSeek Fetch，全程用 `httpx.MockTransport` 离线运行"""

import json

import httpx
import pytest

import app.services.search.deepseek_search as deepseek_mod
import app.tools.web_fetch as web_fetch_mod
from app.services.search.base import SearchProviderError
from app.services.search.deepseek_search import (
    FetchedPage,
    fetch_page,
    validate_fetch_url,
)


@pytest.fixture(autouse=True)
def _stable_fetch_config(monkeypatch):
    """每个用例都不受开发者本机 `backend/.env` 的影响"""
    monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "k")
    monkeypatch.setattr(
        deepseek_mod, "DEEPSEEK_SEARCH_BASE_URL", "https://api.deepseek.com"
    )
    monkeypatch.setattr(deepseek_mod, "DEEPSEEK_FETCH_ENABLED", True)
    monkeypatch.setattr(deepseek_mod, "DEEPSEEK_FETCH_TIMEOUT_SECONDS", 20.0)
    monkeypatch.setattr(web_fetch_mod, "DEEPSEEK_FETCH_MAX_CHARS", 6000)
    # 行为用例放开联网总开关；关闸口径由 TestFetchTool 的独立用例覆盖
    monkeypatch.setattr(web_fetch_mod, "ONLINE_DATA_ENABLED", True)


class TestValidateFetchUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/article",
            "http://example.com",
            "https://例子.测试/路径?q=1",
        ],
    )
    def test_accepts_http_urls(self, url):
        assert validate_fetch_url(url) == url

    def test_strips_surrounding_whitespace(self):
        assert validate_fetch_url("  https://example.com  ") == "https://example.com"

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "example.com",
            "ftp://example.com",
            "https:///path",
            "https://user:pass@example.com",
            "https://example.com/" + "a" * 8200,
        ],
    )
    def test_rejects_invalid_urls(self, url):
        with pytest.raises(ValueError):
            validate_fetch_url(url)


class TestFetchPage:
    @pytest.mark.asyncio
    async def test_posts_url_and_maps_page(self, mock_httpx):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"title": "标题", "content": "# 正文"})

        mock_httpx(handler)
        page = await fetch_page("https://example.com/article")

        assert seen["url"] == "https://api.deepseek.com/v1/tools/fetch"
        assert seen["auth"] == "Bearer k"
        assert seen["body"] == {"url": "https://example.com/article"}
        assert page.title == "标题"
        assert page.content == "# 正文"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload", [{}, {"title": 123, "content": ["x"]}])
    async def test_malformed_payload_degrades_to_empty_page(self, mock_httpx, payload):
        mock_httpx(lambda request: httpx.Response(200, json=payload))
        page = await fetch_page("https://example.com")
        assert page.title == ""
        assert page.content == ""

    @pytest.mark.asyncio
    async def test_http_error_raises_with_status(self, mock_httpx):
        mock_httpx(
            lambda request: httpx.Response(
                403, json={"error": {"message": "blocked by policy"}}
            )
        )
        with pytest.raises(SearchProviderError) as exc:
            await fetch_page("https://example.com")
        assert exc.value.status_code == 403
        assert "blocked by policy" in str(exc.value)

    @pytest.mark.asyncio
    async def test_timeout_raises(self, mock_httpx):
        def handler(request):
            raise httpx.TimeoutException("slow")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="超时"):
            await fetch_page("https://example.com")

    @pytest.mark.asyncio
    async def test_unconfigured_or_disabled_raises_hint(self, monkeypatch):
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "")
        with pytest.raises(SearchProviderError, match="未配置"):
            await fetch_page("https://example.com")

        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "k")
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_FETCH_ENABLED", False)
        with pytest.raises(SearchProviderError, match="已关闭"):
            await fetch_page("https://example.com")

    @pytest.mark.asyncio
    async def test_blank_url_raises(self):
        with pytest.raises(ValueError, match="请提供"):
            await fetch_page("   ")


class TestFetchTool:
    @pytest.mark.asyncio
    async def test_online_gate_off_returns_message(self, monkeypatch):
        async def exploding_fetch(url):
            raise AssertionError(
                "fetch_page should not be called when online data is off"
            )

        monkeypatch.setattr(web_fetch_mod, "ONLINE_DATA_ENABLED", False)
        monkeypatch.setattr(web_fetch_mod, "fetch_page", exploding_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke({"url": "https://example.com"})
        assert "在线数据已由系统关闭" in out

    @pytest.mark.asyncio
    async def test_unconfigured_returns_hint(self, monkeypatch):
        monkeypatch.setattr(web_fetch_mod, "is_fetch_configured", lambda: False)
        monkeypatch.setattr(
            web_fetch_mod, "fetch_configuration_hint", lambda: "网页抓取未配置"
        )
        out = await web_fetch_mod.fetch_web_page.ainvoke({"url": "https://example.com"})
        assert "未配置" in out
        # 模型版文案不得携带配置项名；管理员版细节只进日志
        assert "DEEPSEEK" not in out

    @pytest.mark.asyncio
    async def test_provider_error_detail_is_not_leaked(self, monkeypatch):
        async def failing_fetch(url):
            raise SearchProviderError("抓取失败：目标站点拒绝访问 (HTTP 403)")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", failing_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke(
            {"url": "https://example.com/a"}
        )
        assert "网页抓取暂时不可用" in out
        # 失败文案不得携带内部/英文标记（AGENTS 工具契约：错误文本不得包含异常类型与配置项）
        assert "目标站点" not in out
        assert "HTTP" not in out
        assert "DEEPSEEK" not in out
        assert "Error:" not in out

    @pytest.mark.asyncio
    async def test_invalid_url_does_not_call_service(self, monkeypatch):
        async def exploding_fetch(url):
            raise AssertionError("fetch_page should not be called for an invalid URL")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", exploding_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke({"url": "ftp://example.com"})
        assert "http/https" in out

    @pytest.mark.asyncio
    async def test_success_output_contains_title_url_and_content(self, monkeypatch):
        async def fake_fetch(url):
            return FetchedPage(title="标题", content="正文内容")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", fake_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke(
            {"url": "https://example.com/a"}
        )
        assert "标题" in out
        assert "https://example.com/a" in out
        assert "正文内容" in out

    @pytest.mark.asyncio
    async def test_success_publishes_web_source(self, monkeypatch):
        async def fake_fetch(url):
            return FetchedPage(title="标题", content="正文内容")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", fake_fetch)
        from app.utils.context import SourcesCollector, current_sources

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            out = await web_fetch_mod.fetch_web_page.ainvoke(
                {"url": "https://example.com/a"}
            )
        finally:
            current_sources.reset(token)

        items = collector.items
        assert len(items) == 1
        assert items[0]["collection"] == "web"
        assert items[0]["title"] == "标题"
        assert items[0]["source_url"] == "https://example.com/a"
        assert "[参考 1]" in out, "正文必须带上与来源面板一致的编号，否则模型无号可标"

    @pytest.mark.asyncio
    async def test_long_content_is_truncated(self, monkeypatch):
        monkeypatch.setattr(web_fetch_mod, "DEEPSEEK_FETCH_MAX_CHARS", 5)

        async def fake_fetch(url):
            return FetchedPage(title="T", content="0123456789")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", fake_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke(
            {"url": "https://example.com/a"}
        )
        assert "01234" in out
        assert "56789" not in out
        assert "正文已截断" in out

    @pytest.mark.asyncio
    async def test_empty_content_message(self, monkeypatch):
        async def fake_fetch(url):
            return FetchedPage(title="空页", content="")

        monkeypatch.setattr(web_fetch_mod, "fetch_page", fake_fetch)
        out = await web_fetch_mod.fetch_web_page.ainvoke(
            {"url": "https://example.com/a"}
        )
        assert "没有可提取的正文" in out

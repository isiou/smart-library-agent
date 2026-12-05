"""搜索 Provider 的响应映射与配置门控，全程走 `httpx.MockTransport`"""

import json

import httpx
import pytest

import app.services.search.baidu as baidu_mod
import app.services.search.bocha as bocha_mod
import app.services.search.deepseek_search as deepseek_mod
import app.services.search.searxng as searxng_mod
from app.services.search.base import SearchProviderError, SearchResult, request_json
from app.services.search.deepseek_search import DeepSeekSearchProvider
from app.services.search.factory import get_search_provider


class TestBocha:
    @pytest.mark.asyncio
    async def test_maps_wrapped_data_envelope(self, mock_httpx):
        """测试mapswrapped数据envelope信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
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
        """测试mapsunwrappedenvelope信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """

        def handler(request):
            """处理器信息"""
            return httpx.Response(
                200,
                json={
                    "_type": "SearchResponse",
                    "webPages": {"value": [{"name": "T", "url": "u", "snippet": "s"}]},
                },
            )

        mock_httpx(handler)
        results = await bocha_mod.BochaSearchProvider().search("q", 5)
        assert results[0].snippet == "s"  # 回退到 `snippet`

    @pytest.mark.asyncio
    async def test_respects_limit(self, mock_httpx):
        """测试respects上限信息"""

        def handler(request):
            """处理器信息"""
            return httpx.Response(
                200,
                json={"data": {"webPages": {"value": [{"name": f"t{i}", "url": "u"} for i in range(10)]}}},
            )

        mock_httpx(handler)
        assert len(await bocha_mod.BochaSearchProvider().search("q", 3)) == 3

    @pytest.mark.asyncio
    async def test_error_code_raises(self, mock_httpx):
        """测试错误代码抛出信息"""
        mock_httpx(lambda request: httpx.Response(200, json={"code": 403, "msg": "bad key"}))
        with pytest.raises(SearchProviderError, match="bad key"):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    @pytest.mark.asyncio
    async def test_http_error_raises(self, mock_httpx):
        """测试HTTP错误抛出信息"""
        mock_httpx(lambda request: httpx.Response(500, text="boom"))
        with pytest.raises(SearchProviderError):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    @pytest.mark.asyncio
    async def test_timeout_raises(self, mock_httpx):
        """测试timeout抛出信息"""

        def handler(request):
            """处理器信息"""
            raise httpx.TimeoutException("slow")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="超时"):
            await bocha_mod.BochaSearchProvider().search("q", 5)

    def test_configuration_gated_on_api_key(self, monkeypatch):
        """测试configurationgatedAPI键信息"""
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "")
        assert bocha_mod.BochaSearchProvider.is_configured() is False
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "k")
        assert bocha_mod.BochaSearchProvider.is_configured() is True


class TestBaidu:
    @pytest.mark.asyncio
    async def test_maps_references(self, mock_httpx, monkeypatch):
        """测试mapsreferences信息

        Args:
            mock_httpx: 参数值
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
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
        """测试缺失references抛出信息"""
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")
        mock_httpx(lambda request: httpx.Response(200, json={"message": "quota exceeded"}))
        with pytest.raises(SearchProviderError, match="quota exceeded"):
            await baidu_mod.BaiduSearchProvider().search("q", 5)

    def test_configuration_gated_on_api_key(self, monkeypatch):
        """测试configurationgatedAPI键信息"""
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "")
        assert baidu_mod.BaiduSearchProvider.is_configured() is False
        monkeypatch.setattr(baidu_mod, "BAIDU_API_KEY", "k")
        assert baidu_mod.BaiduSearchProvider.is_configured() is True


class TestSearxng:
    @pytest.mark.asyncio
    async def test_maps_results(self, mock_httpx):
        """测试mapsresults信息"""

        def handler(request):
            """处理器信息"""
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
        """测试connection错误抛出信息"""

        def handler(request):
            """处理器信息"""
            raise httpx.ConnectError("refused")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="暂不可用"):
            await searxng_mod.SearxngSearchProvider().search("q", 5)


class TestDeepSeek:
    @pytest.fixture(autouse=True)
    def _stable_config(self, monkeypatch):
        """stable配置信息"""
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "k")
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_BASE_URL", "https://api.deepseek.com")
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_NEED_CONTENT", False)
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_CONTENT_MAX_CHARS", 1200)

    @pytest.mark.asyncio
    async def test_sends_payload_and_maps_fields(self, mock_httpx):
        """测试sends载荷maps字段信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """
        seen = {}

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            seen["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "《三体》",
                            "url": "https://example.com/santi",
                            "snippet": "短摘要",
                            "summary": "长摘要",
                            "content": "网页正文",
                            "site_name": "Example",
                            "date": "2026-06-01T00:00:00+00:00",
                        }
                    ]
                },
            )

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("三体", 3)

        assert seen["url"] == "https://api.deepseek.com/v1/tools/search"
        assert seen["auth"] == "Bearer k"
        assert seen["body"] == {"query": "三体", "count": 3, "need_content": False}
        assert len(results) == 1
        assert results[0].title == "《三体》"
        assert results[0].snippet == "短摘要"
        assert results[0].summary == "长摘要"
        assert results[0].content == "网页正文"
        assert results[0].site_name == "Example"
        assert results[0].published == "2026-06-01T00:00:00+00:00"

    @pytest.mark.asyncio
    async def test_need_content_is_forwarded(self, mock_httpx, monkeypatch):
        """测试need内容判断forwarded信息"""
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_NEED_CONTENT", True)
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 5)
        assert seen["body"]["need_content"] is True

    @pytest.mark.asyncio
    async def test_content_is_clipped(self, mock_httpx, monkeypatch):
        """测试内容判断clipped信息"""
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_CONTENT_MAX_CHARS", 10)

        def handler(request):
            """处理器信息"""
            return httpx.Response(200, json={"results": [{"content": "0123456789ABCDEF"}]})

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("q", 5)
        assert results[0].content.startswith("0123456789")
        assert "已截断" in results[0].content
        assert "ABCDEF" not in results[0].content

    @pytest.mark.asyncio
    async def test_respects_limit(self, mock_httpx):
        """测试respects上限信息"""

        def handler(request):
            """处理器信息"""
            return httpx.Response(
                200,
                json={"results": [{"title": f"t{i}", "url": "u"} for i in range(10)]},
            )

        mock_httpx(handler)
        assert len(await DeepSeekSearchProvider().search("q", 3)) == 3

    @pytest.mark.asyncio
    async def test_count_is_capped_at_api_maximum(self, mock_httpx):
        """测试统计判断cappedAPImaximum信息"""
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 100)
        assert seen["body"]["count"] == 50

    @pytest.mark.asyncio
    async def test_long_query_is_truncated(self, mock_httpx):
        """测试long查询判断truncated信息"""
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("图" * 200, 5)
        assert len(seen["body"]["query"]) == 128

    @pytest.mark.asyncio
    async def test_blank_query_raises(self):
        """测试空白查询抛出信息"""
        with pytest.raises(SearchProviderError, match="不能为空"):
            await DeepSeekSearchProvider().search("   ", 5)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"results": None},
            {"results": "not-a-list"},
            {"results": [1, "x"]},
        ],
    )
    async def test_malformed_payload_degrades_to_empty(self, mock_httpx, payload):
        """测试malformed载荷degrades空值信息"""
        mock_httpx(lambda request: httpx.Response(200, json=payload))
        assert await DeepSeekSearchProvider().search("q", 5) == []

    @pytest.mark.asyncio
    async def test_non_string_fields_degrade_to_empty(self, mock_httpx):
        """测试non字符串字段degrade空值信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": 123,
                            "url": None,
                            "snippet": ["x"],
                            "summary": {"x": 1},
                            "content": 5,
                            "site_name": None,
                            "date": 2026,
                        }
                    ]
                },
            )

        mock_httpx(handler)
        result = (await DeepSeekSearchProvider().search("q", 5))[0]
        assert (
            result.title,
            result.url,
            result.snippet,
            result.summary,
            result.content,
        ) == (
            "",
            "",
            "",
            "",
            "",
        )
        assert (result.site_name, result.published) == ("", "")

    @pytest.mark.asyncio
    async def test_http_error_raises(self, mock_httpx):
        """测试HTTP错误抛出信息"""
        mock_httpx(lambda request: httpx.Response(500, text="boom"))
        with pytest.raises(SearchProviderError) as exc:
            await DeepSeekSearchProvider().search("q", 5)
        assert exc.value.status_code == 500

    @pytest.mark.asyncio
    async def test_timeout_raises(self, mock_httpx):
        """测试timeout抛出信息"""

        def handler(request):
            """处理器信息"""
            raise httpx.TimeoutException("slow")

        mock_httpx(handler)
        with pytest.raises(SearchProviderError, match="超时"):
            await DeepSeekSearchProvider().search("q", 5)

    def test_configuration_gated_on_api_key(self, monkeypatch):
        """测试configurationgatedAPI键信息"""
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "")
        assert DeepSeekSearchProvider.is_configured() is False
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "k")
        assert DeepSeekSearchProvider.is_configured() is True

    def test_configuration_hint_is_actionable(self):
        """测试configuration提示判断actionable信息"""
        hint = DeepSeekSearchProvider.configuration_hint()
        assert "DEEPSEEK_API_KEY" in hint
        assert "api-docs.deepseek.com" in hint

    @pytest.mark.asyncio
    async def test_maps_ranking_and_icon_fields(self, mock_httpx):
        """测试mapsrankingicon字段信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "t",
                            "url": "u",
                            "site_icon": "https://example.com/favicon.ico",
                            "rerank_score": 2.4,
                            "authority": 3,
                        }
                    ]
                },
            )

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("q", 5)
        assert results[0].site_icon == "https://example.com/favicon.ico"
        assert results[0].rerank_score == 2.4
        assert results[0].authority == 3

    @pytest.mark.asyncio
    async def test_ranking_fields_degrade_on_bad_types(self, mock_httpx):
        """测试ranking字段degradebadtypes信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """

        def handler(request):
            """处理器信息"""
            return httpx.Response(
                200,
                json={"results": [{"site_icon": None, "rerank_score": "high", "authority": None}]},
            )

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("q", 5)
        assert results[0].site_icon == ""
        assert results[0].rerank_score == 0.0
        assert results[0].authority == -1

    @pytest.mark.asyncio
    async def test_ori_question_is_forwarded(self, mock_httpx):
        """测试oriquestion判断forwarded信息"""
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 5, ori_question="帮我找三体的相关资料")
        assert seen["body"]["ori_question"] == "帮我找三体的相关资料"

    @pytest.mark.asyncio
    async def test_ori_question_omitted_when_empty(self, mock_httpx):
        """测试oriquestionomitted空值信息"""
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 5)
        assert "ori_question" not in seen["body"]


class TestFactory:
    def test_none_disables_search(self, monkeypatch):
        """测试空disables检索信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "none")
        assert get_search_provider() is None

    def test_unknown_provider_returns_none(self, monkeypatch):
        """测试未知提供方返回空信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bogus")
        assert get_search_provider() is None

    def test_unconfigured_provider_returns_none(self, monkeypatch):
        """测试unconfigured提供方返回空信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bocha")
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "")
        assert get_search_provider() is None

    def test_configured_provider_returned(self, monkeypatch):
        """测试configured提供方returned信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "bocha")
        monkeypatch.setattr(bocha_mod, "BOCHA_API_KEY", "k")
        provider = get_search_provider()
        assert provider is not None and provider.name == "bocha"

    def test_deepseek_provider_returned_when_configured(self, monkeypatch):
        """测试DeepSeek提供方returnedconfigured信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "deepseek")
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "k")
        provider = get_search_provider()
        assert provider is not None and provider.name == "deepseek"

    def test_deepseek_provider_returns_none_when_unconfigured(self, monkeypatch):
        """测试DeepSeek提供方返回空unconfigured信息"""
        monkeypatch.setattr("app.services.search.factory.SEARCH_PROVIDER", "deepseek")
        monkeypatch.setattr(deepseek_mod, "DEEPSEEK_SEARCH_API_KEY", "")
        assert get_search_provider() is None


class TestToolIntegration:
    @pytest.mark.asyncio
    async def test_tool_reports_when_unconfigured(self, monkeypatch):
        """测试工具报告unconfigured信息"""
        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: None)
        from app.tools.online_search import search_web

        # Agent 调用异步 `@tool` 走的就是 `.ainvoke`
        message = await search_web.ainvoke({"query": "三体"})
        assert "未启用" in message

    @pytest.mark.asyncio
    async def test_tool_formats_results(self, monkeypatch):
        """测试工具formatsresults信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                from app.services.search.base import SearchResult

                return [SearchResult(title="《三体》", url="https://x", snippet="s")]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web

        out = await search_web.ainvoke({"query": "三体"})
        assert "《三体》" in out and "https://x" in out

    @pytest.mark.asyncio
    async def test_tool_publishes_web_sources_to_the_request_collector(self, monkeypatch):
        """测试工具publishesweb来源请求collector信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                from app.services.search.base import SearchResult

                return [
                    SearchResult(title="《三体》", url="https://x/one", site_name="Example"),
                    SearchResult(title="《三体》书评", url="https://x/two"),
                ]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import SourcesCollector, current_sources

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            await search_web.ainvoke({"query": "三体"})
        finally:
            current_sources.reset(token)

        items = collector.items
        assert [item["collection"] for item in items] == ["web", "web"]
        assert items[0]["source_url"] == "https://x/one"
        assert items[0]["site_name"] == "Example"
        assert items[1]["source_url"] == "https://x/two"

    @pytest.mark.asyncio
    async def test_tool_publishes_site_icon(self, monkeypatch):
        """测试工具publishessiteicon信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                from app.services.search.base import SearchResult

                return [
                    SearchResult(
                        title="t",
                        url="https://x/one",
                        site_icon="https://x/favicon.ico",
                    )
                ]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import SourcesCollector, current_sources

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            await search_web.ainvoke({"query": "q"})
        finally:
            current_sources.reset(token)
        assert collector.items[0]["site_icon"] == "https://x/favicon.ico"

    @pytest.mark.asyncio
    async def test_tool_numbers_results_with_global_indices(self, monkeypatch):
        """编号要接着本轮已有来源往下排，不能用结果自带的 1、2"""
        # 回归绊线：局部编号与来源面板的全局编号错位时，角标会指向另一条来源，而且不报错

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                from app.services.search.base import SearchResult

                return [
                    SearchResult(title="结果一", url="https://x/one"),
                    SearchResult(title="结果二", url="https://x/two"),
                ]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import SourcesCollector, current_sources

        collector = SourcesCollector()
        collector.add([{"collection": "knowledge_entries", "entry_id": 1, "title": "已有资料"}])
        token = current_sources.set(collector)
        try:
            out = await search_web.ainvoke({"query": "三体"})
        finally:
            current_sources.reset(token)

        assert "[参考 2]" in out and "[参考 3]" in out
        assert "[参考 1]" not in out, "结果编号必须从收集器分配，不能从 1 重新开始"

    @pytest.mark.asyncio
    async def test_tool_hides_provider_error_detail(self, monkeypatch):
        """上游错误文本（含 Provider 原始 message）不得进模型上下文，只留日志"""

        class FailingProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                raise SearchProviderError("在线搜索出错 (HTTP 401)：Authentication Fails")

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FailingProvider())
        from app.tools.online_search import search_web

        out = await search_web.ainvoke({"query": "x"})
        assert out == "联网搜索服务暂时不可用，请稍后重试。"
        # 失败文案不得携带内部/英文标记（AGENTS 工具契约：错误文本不得包含异常类型与配置项）
        assert "HTTP" not in out
        assert "code=" not in out
        assert "DEEPSEEK" not in out
        assert "Error:" not in out
        assert "Authentication Fails" not in out

    @pytest.mark.asyncio
    async def test_tool_renders_summary_content_and_metadata(self, monkeypatch):
        """测试工具renders摘要内容metadata信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息

                Args:
                    query: 查询参数
                    limit: 上限参数
                    ori_question: 参数值

                Returns:
                    处理结果
                """
                return [
                    SearchResult(
                        title="《三体》",
                        url="https://x",
                        snippet="SNIPPET_FALLBACK",
                        summary="SUMMARY_PRIMARY",
                        content="BODY_CONTENT",
                        site_name="Example",
                        published="2026-06-01",
                    )
                ]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web

        out = await search_web.ainvoke({"query": "三体"})
        assert "SUMMARY_PRIMARY" in out
        assert "SNIPPET_FALLBACK" not in out
        assert "BODY_CONTENT" in out
        assert "Example" in out and "2026-06-01" in out

    @pytest.mark.asyncio
    async def test_tool_blank_query_does_not_call_provider(self, monkeypatch):
        """测试工具空白查询doescall提供方信息

        Args:
            monkeypatch: 参数值

        Raises:
            AssertionError: 异常情形
        """

        class ExplodingProvider:
            name = "boom"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                raise AssertionError("provider should not be called")

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: ExplodingProvider())
        from app.tools.online_search import search_web

        out = await search_web.ainvoke({"query": "   "})
        assert "请提供" in out

    @pytest.mark.asyncio
    async def test_tool_passes_current_question_as_ori_question(self, monkeypatch):
        """测试工具passescurrentquestionoriquestion信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        seen = {}

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                seen["ori_question"] = ori_question
                return []

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import current_question

        token = current_question.set("最近有什么科幻新书")
        try:
            await search_web.ainvoke({"query": "科幻新书"})
        finally:
            current_question.reset(token)
        assert seen["ori_question"] == "最近有什么科幻新书"

    @pytest.mark.asyncio
    async def test_tool_falls_back_to_query_without_context(self, monkeypatch):
        """没有本轮问题时把检索词当作 `ori_question`，不能传空串让上游省略该键"""

        seen = {}

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                """检索信息"""
                seen["ori_question"] = ori_question
                return []

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web

        await search_web.ainvoke({"query": "科幻新书"})
        assert seen["ori_question"] == "科幻新书"


class TestRequestJsonErrors:
    @pytest.mark.asyncio
    async def test_http_error_includes_provider_detail_and_status(self, mock_httpx):
        """测试HTTP错误包含提供方详情状态"""
        mock_httpx(lambda request: httpx.Response(401, json={"error": {"message": "Authentication Fails"}}))
        with pytest.raises(SearchProviderError) as exc:
            await request_json("https://example.com")
        assert exc.value.status_code == 401
        assert "Authentication Fails" in str(exc.value)

    @pytest.mark.asyncio
    async def test_non_json_error_body_keeps_generic_message(self, mock_httpx):
        """测试nonJSON错误body保持generic消息信息"""
        mock_httpx(lambda request: httpx.Response(500, text="boom"))
        with pytest.raises(SearchProviderError) as exc:
            await request_json("https://example.com")
        assert exc.value.status_code == 500
        assert "在线搜索出错" in str(exc.value)

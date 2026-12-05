"""校验 DeepSeek 接口端点、认证、请求参数与流式事件与官方文档一致；基准为 https://api-docs.deepseek.com/zh-cn/guides/build_a_chatbot 与 https://api-docs.deepseek.com/zh-cn/guides/responses_api"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx2
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

import app.services.llm_factory as factory
from app.services.agent_service import AgentService, effective_thinking
from app.services.deepseek import DeepSeekChatOpenAI
from app.services.deepseek.endpoints import api_url, tools_endpoint, tts_ws_url
from app.services.deepseek.reasoning import install_reasoning_text_stream
from app.services.deepseek.safety import REFUSAL_ANSWER, extract_refusal
from app.services.deepseek.server_web_tools import extract_citations
from app.tools.registry import ToolRegistry
from app.utils.context import SourcesCollector, current_sources


def _completion() -> dict:
    """最小可解析的 Responses 响应体"""
    return {
        "id": "resp_test",
        "object": "response",
        "created_at": 0,
        "status": "completed",
        "model": "deepseek-flash",
        "output": [
            {
                "type": "message",
                "id": "msg_test",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "ok", "annotations": []}],
            }
        ],
        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
    }


def _capture(seen: dict) -> httpx2.Client:
    """记录出站请求并返回固定响应"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        """处理器信息"""
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, json=_completion())

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def _model(seen: dict, **kwargs) -> DeepSeekChatOpenAI:
    """构造一个走 mock 传输的 DeepSeek 模型"""
    return DeepSeekChatOpenAI(
        model="deepseek-flash",
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        use_responses_api=True,
        reasoning_effort="none",
        http_client=_capture(seen),
        **kwargs,
    )


class TestEndpointContract:
    def test_responses_endpoint_has_no_v1_prefix(self):
        """文档的 base_url 不带 /v1，响应端点就是 /responses"""
        assert api_url("https://api.deepseek.com", "/responses") == "https://api.deepseek.com/responses"

    def test_tools_endpoint_keeps_single_v1(self):
        """Search / Fetch 在 /v1/tools 下；基址误带 /v1 时不能拼成 /v1/v1"""
        assert tools_endpoint("https://api.deepseek.com", "search") == (
            "https://api.deepseek.com/v1/tools/search"
        )
        assert tools_endpoint("https://api.deepseek.com/v1", "fetch") == (
            "https://api.deepseek.com/v1/tools/fetch"
        )

    def test_tts_ws_url_converts_scheme_and_query(self):
        """TTS 走 WebSocket：https 转 wss，音色与格式固定在查询串里"""
        assert tts_ws_url("https://api.deepseek.com", "stella") == (
            "wss://api.deepseek.com/v1/tools/tts?voice_id=stella&format=pcm&filter_markdown=true"
        )

    def test_tts_ws_url_tolerates_v1_suffix(self):
        """基址误带 /v1 时不能拼成 /v1/v1/tools/tts"""
        assert tts_ws_url("https://api.deepseek.com/v1", "tide") == (
            "wss://api.deepseek.com/v1/tools/tts?voice_id=tide&format=pcm&filter_markdown=true"
        )

    def test_tts_ws_url_tolerates_trailing_slash(self):
        """基址带尾斜杠时不能拼出双斜杠"""
        assert tts_ws_url("https://api.deepseek.com/", "stella") == (
            "wss://api.deepseek.com/v1/tools/tts?voice_id=stella&format=pcm&filter_markdown=true"
        )


class TestResponsesPayload:
    def test_request_matches_documented_shape(self):
        """model / input / reasoning / stream 与文档一致，且认证走 Bearer"""
        seen: dict = {}
        _model(seen).invoke([HumanMessage("你好")])

        assert seen["url"] == "https://api.deepseek.com/responses"
        assert seen["headers"]["authorization"] == "Bearer sk-test"
        body = seen["body"]
        assert body["model"] == "deepseek-flash"
        assert body["reasoning"] == {"effort": "none"}
        assert body["input"] == [{"content": "你好", "role": "user", "type": "message"}]

    def test_server_tools_are_appended_after_function_tools(self):
        """服务端联网工具与本地 function 工具同时声明，类型名按文档原样传入"""
        seen: dict = {}
        model = _model(
            seen,
            server_tools=("deepseek_web_search", "deepseek_read_url"),
        ).bind_tools(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "search_books",
                        "description": "馆藏检索",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ]
        )
        model.invoke([HumanMessage("hi")])

        tools = seen["body"]["tools"]
        assert [item["type"] for item in tools] == [
            "function",
            "deepseek_web_search",
            "deepseek_read_url",
        ]
        assert tools[1] == {
            "type": "deepseek_web_search",
            "name": "deepseek_web_search",
        }

    def test_safety_check_and_output_limit_are_forwarded(self):
        """safety_check 与 max_output_tokens 都是文档支持的顶层字段"""
        seen: dict = {}
        model = _model(
            seen,
            extra_body={"safety_check": {"level": "high"}},
            model_kwargs={"max_output_tokens": 2048},
        )
        model.invoke([HumanMessage("hi")])

        assert seen["body"]["safety_check"] == {"level": "high"}
        assert seen["body"]["max_output_tokens"] == 2048

    @pytest.mark.asyncio
    async def test_input_file_block_reaches_request_body(self):
        """附件 input_file 块经 LangChain 原生透传，升级后被丢弃即红"""
        seen: dict = {}

        def handler(request: httpx2.Request) -> httpx2.Response:
            """处理器信息"""
            seen["body"] = json.loads(request.content)
            return httpx2.Response(200, json=_completion())

        message = HumanMessage(
            content=[
                {"type": "text", "text": "读一下附件"},
                {"type": "input_file", "file_id": "file-api-1"},
            ]
        )
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            model = DeepSeekChatOpenAI(
                model="deepseek-flash",
                api_key="sk-test",
                base_url="https://api.deepseek.com",
                use_responses_api=True,
                reasoning_effort="none",
                http_async_client=client,
            )
            await model.ainvoke([message])

        content = seen["body"]["input"][0]["content"]
        assert {"type": "input_file", "file_id": "file-api-1"} in content


class TestFactoryWiring:
    def test_plain_request_disables_thinking(self, monkeypatch):
        """测试plain请求disablesthinking信息"""
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        model = factory.build_chat_model()
        assert model.reasoning_effort == "none"
        assert model.temperature == pytest.approx(factory.LLM_TEMPERATURE)

    def test_thinking_request_omits_temperature(self, monkeypatch):
        """文档：思考模式不支持 temperature，因此不传而不是传了被忽略"""
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        model = factory.build_chat_model(thinking=True)
        assert model.temperature is None
        assert model.reasoning_effort == "high"

    def test_server_web_tools_follow_the_per_turn_switch(self, monkeypatch):
        """测试服务端webtoolsfollowperturnswitch信息"""
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "server_web_tools_available", lambda: True)

        assert factory.build_chat_model(web_search=True).server_tools == (
            "deepseek_web_search",
            "deepseek_read_url",
        )
        assert factory.build_chat_model(web_search=False).server_tools == ()

    def test_safety_check_is_omitted_when_off(self, monkeypatch):
        """测试safety检查判断omittedoff信息"""
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_SAFETY_CHECK", "off")
        assert factory.build_chat_model().extra_body is None

    def test_safety_check_is_forwarded_when_enabled(self, monkeypatch):
        """测试safety检查判断forwardedenabled信息"""
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_SAFETY_CHECK", "high")
        assert factory.build_chat_model().extra_body == {"safety_check": {"level": "high"}}


class TestReasoningStream:
    def test_reasoning_delta_uses_reasoning_text_block(self):
        """思考正文属于 content 的 reasoning_text，summary 必须为空"""
        install_reasoning_text_stream()
        import langchain_openai.chat_models.base as base

        chunk = SimpleNamespace(
            type="response.reasoning_text.delta",
            delta="先检索",
            output_index=0,
            item_id="rs_test",
        )
        _, _, _, generation = base._convert_responses_chunk_to_generation_chunk(
            chunk,
            0,
            0,
            0,
            schema=None,
            metadata={},
            has_reasoning=False,
            output_version=None,
            item_output_indices={},
        )

        block = generation.message.content[0]
        assert block["type"] == "reasoning"
        assert block["summary"] == []
        assert block["content"] == [{"type": "reasoning_text", "text": "先检索"}]

    def test_reasoning_blocks_aggregate_without_losing_text(self):
        """测试推理blocksaggregatelosing文本信息

        Returns:
            处理结果
        """
        install_reasoning_text_stream()
        import langchain_openai.chat_models.base as base

        def convert(delta: str):
            """convert信息

            Args:
                delta: 文本结果

            Returns:
                处理结果
            """
            chunk = SimpleNamespace(
                type="response.reasoning_text.delta",
                delta=delta,
                output_index=0,
                item_id="rs_test",
            )
            return base._convert_responses_chunk_to_generation_chunk(
                chunk,
                0,
                0,
                0,
                schema=None,
                metadata={},
                has_reasoning=False,
                output_version=None,
                item_output_indices={},
            )[3]

        first = convert("思考")
        second = convert("继续")
        merged = AIMessageChunk(content="") + first.message + second.message
        texts = [
            item["text"]
            for block in merged.content
            if isinstance(block, dict)
            for item in block.get("content", [])
        ]
        assert "".join(texts) == "思考继续"


class TestCitationsAndRefusal:
    def test_url_citations_become_web_sources(self):
        """测试链接citationsbecomeweb来源信息"""
        message = AIMessage(
            content=[
                {
                    "type": "text",
                    "text": "回答",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url": "https://example.com/a",
                            "title": "示例",
                            "start_index": 0,
                            "end_index": 2,
                        },
                        {
                            "type": "url_citation",
                            "url": "https://example.com/a",
                            "title": "重复",
                        },
                    ],
                }
            ]
        )
        sources = extract_citations(message)
        assert sources == [
            {
                "collection": "web",
                "title": "示例",
                "source_url": "https://example.com/a",
                "site_name": "example.com",
            }
        ]

    def test_refusal_block_is_detected(self):
        """测试refusal块判断detected信息"""
        message = AIMessage(content=[{"type": "refusal", "refusal": "blocked"}])
        assert extract_refusal(message) == "blocked"
        assert extract_refusal(AIMessage(content="正常回答")) is None


class TestToolFiltering:
    def test_local_web_tools_can_be_excluded(self):
        """测试本地webtools判断beexcluded信息"""
        ToolRegistry.initialize_defaults()
        names = {tool.name for tool in ToolRegistry.get_all(exclude=("search_web", "fetch_web_page"))}
        assert "search_web" not in names
        assert "fetch_web_page" not in names
        assert "search_books" in names


class _FakeChunk:
    """最小流式分片：只暴露回答文本与思考内容"""

    def __init__(self, content: str = "", reasoning: str | None = None):
        """初始化信息"""
        self.content = content
        self.additional_kwargs = {"reasoning_content": reasoning} if reasoning is not None else {}
        self.tool_call_chunks: list = []


class _FakeAgent:
    """按预设延迟回放事件的 Agent 替身"""

    def __init__(self, events: list[tuple[float, dict]]):
        """初始化信息"""
        self.events = events

    async def astream_events(self, *args, **kwargs):
        """astreamevents信息"""
        for delay, event in self.events:
            if delay:
                await asyncio.sleep(delay)
            yield event


def _install_fake_agent(monkeypatch, events: list[tuple[float, dict]]) -> None:
    """installfakeagent信息"""

    async def fake_get_agent(cls, persona_key=None, thinking=False, server_web=False):
        """fake获取agent信息"""
        return _FakeAgent(events)

    monkeypatch.setattr(AgentService, "_get_agent", classmethod(fake_get_agent))


async def _run(monkeypatch, events: list[tuple[float, dict]], **kwargs) -> list[dict]:
    """运行信息"""
    _install_fake_agent(monkeypatch, events)
    return [
        event async for event in AgentService.run_stream([{"role": "user", "content": "测试问题"}], **kwargs)
    ]


class TestRefusalHandling:
    async def test_refusal_replaces_streamed_answer(self, monkeypatch):
        """拒答必须撤回已下发正文，再换成固定文案"""
        refusal = AIMessage(content=[{"type": "refusal", "refusal": "blocked"}])
        events = [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.0,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _FakeChunk("部分")},
                },
            ),
            (
                0.2,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _FakeChunk("回答")},
                },
            ),
            (
                0.0,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": refusal},
                },
            ),
        ]
        emitted = await _run(monkeypatch, events)

        types = [event["type"] for event in emitted]
        assert types[:2] == ["metadata", "token"]
        assert {"type": "token_reset", "data": {"keep_chars": 0}} in emitted
        assert {"type": "token", "data": {"text": REFUSAL_ANSWER}} in emitted

    async def test_refusal_without_streamed_text_still_answers(self, monkeypatch):
        """没有正文时也要给出拒答文案，不能是空回答"""
        refusal = AIMessage(content=[{"type": "refusal", "refusal": "blocked"}])
        events = [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.0,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": refusal},
                },
            ),
        ]
        emitted = await _run(monkeypatch, events)

        assert {"type": "token", "data": {"text": REFUSAL_ANSWER}} in emitted


class TestServerWebCitations:
    async def test_url_citations_become_sources(self, monkeypatch):
        """服务端联网模式下，引用注解要进来源收集器，由 SSE 下发"""
        monkeypatch.setattr("app.services.agent_service.server_web_tools_available", lambda: True)
        collector = SourcesCollector()
        token = current_sources.set(collector)

        answer = AIMessage(
            content=[
                {
                    "type": "text",
                    "text": "回答",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url": "https://example.com/a",
                            "title": "示例",
                        }
                    ],
                }
            ]
        )
        events = [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.0,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": answer},
                },
            ),
        ]
        try:
            await _run(monkeypatch, events, web_search=True)
        finally:
            current_sources.reset(token)

        assert collector.items == [
            {
                "collection": "web",
                "title": "示例",
                "source_url": "https://example.com/a",
                "site_name": "example.com",
                "index": 1,
            }
        ]


class _FakeCompletions:
    """记录 Chat Completions 的请求参数"""

    def __init__(self, seen: dict):
        """初始化信息"""
        self.seen = seen

    def create(self, **kwargs):
        """创建信息"""
        self.seen.update(kwargs)
        message = SimpleNamespace(content="整理结果")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _FakeOpenAI:
    """只暴露 `chat.completions.create` 的最小客户端"""

    def __init__(self, seen: dict):
        """初始化信息"""
        self.chat = SimpleNamespace(completions=_FakeCompletions(seen))


class TestForcedThinking:
    """服务端约束：客户端工具 + 服务端联网 / 高等级审核必须处于思考模式"""

    def test_server_web_forces_thinking(self):
        """测试服务端webforcesthinking信息"""
        assert effective_thinking(False, True) is True

    def test_user_choice_is_preserved(self):
        """测试用户choice判断preserved信息"""
        assert effective_thinking(True, False) is True
        assert effective_thinking(False, False) is False

    def test_safety_high_forces_thinking(self, monkeypatch):
        """测试safetyhighforcesthinking信息"""
        monkeypatch.setattr("app.services.agent_service.safety_check_requires_thinking", lambda: True)
        assert effective_thinking(False, False) is True

    async def test_reasoning_is_hidden_when_user_did_not_ask(self, monkeypatch):
        """强制思考时不能把思考过程显示给没打开开关的用户"""
        events = [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.0,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _FakeChunk("答案", reasoning="内部推理")},
                },
            ),
            (
                0.0,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage("答案")},
                },
            ),
        ]
        emitted = await _run(monkeypatch, events)

        assert not [event for event in emitted if event["type"] == "reasoning"]
        done = [event for event in emitted if event["type"] == "done"][-1]
        assert done["data"]["reasoning"] == ""
        assert done["data"]["reasoning_seconds"] is None


class TestDocumentRefine:
    def test_sdk_client_preserves_timeout_budgets(self, monkeypatch):
        """用真实 SDK 构造客户端，覆盖 HTTPX 与 HTTPX2 的超时类型边界"""
        from app.services import document_service

        monkeypatch.setattr(document_service, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(document_service, "_deepseek_client", None)

        with document_service._get_deepseek_client() as client:
            assert client.timeout.connect == document_service.LLM_CONNECT_TIMEOUT_SECONDS
            assert client.timeout.pool == document_service.LLM_CONNECT_TIMEOUT_SECONDS
            assert client.timeout.read == document_service.LLM_READ_TIMEOUT_SECONDS
            assert client.timeout.write == document_service.LLM_READ_TIMEOUT_SECONDS
            assert client.max_retries == 0

    def test_thinking_is_disabled_explicitly(self, monkeypatch):
        """文档：思考模式默认开启且不支持 temperature，整理链路必须显式关闭"""
        from app.services import document_service

        seen: dict = {}
        monkeypatch.setattr(document_service, "_get_deepseek_client", lambda: _FakeOpenAI(seen))

        assert document_service._invoke_deepseek("系统提示", "正文") == "整理结果"
        assert seen["extra_body"] == {"thinking": {"type": "disabled"}}
        assert seen["temperature"] == 0.1
        assert seen["stream"] is False

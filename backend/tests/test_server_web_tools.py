"""服务端联网工具：捕获、落库、时间线与多轮回传"""

from __future__ import annotations

import json
import logging

import httpx2
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.services.agent_service import AgentService


def _search_item(
    item_id: str = "srvtoolu_s_1", kind: str = "search", status: str = "completed"
) -> dict:
    """构造一个流式聚合后的 `web_search_call` 块；`index` 是聚合器留下的临时键"""
    return {
        "type": "web_search_call",
        "id": item_id,
        "status": status,
        "kind": kind,
        "action": {"type": "search", "queries": ["厦门大学 图书馆"]},
        # signature 是回传上游的关键字段，捕获时只允许剥 `index`
        "signature": "sig-probe-1",
        "index": 0,
    }


def _captured(item: dict) -> dict:
    """落库与 done 携带的形态：剥掉 `index`"""
    return {key: value for key, value in item.items() if key != "index"}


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


class _FakeAgent:
    """按脚本回放事件的 Agent 替身"""

    def __init__(self, events: list[dict]):
        self.events = events

    async def astream_events(self, *args, **kwargs):
        """逐个发出预设事件"""
        for event in self.events:
            yield event


def _install_agent(monkeypatch, events: list[dict]) -> None:
    """把假 Agent 安装进 AgentService"""

    async def fake_get_agent(cls, persona_key=None, thinking=False, server_web=False):
        """返回假 Agent 的工厂桩"""
        return _FakeAgent(events)

    monkeypatch.setattr(AgentService, "_get_agent", classmethod(fake_get_agent))


async def _collect() -> list[dict]:
    """驱动 run_stream 并收集全部事件"""
    emitted: list[dict] = []
    async for event in AgentService.run_stream(
        [{"role": "user", "content": "测试问题"}]
    ):
        emitted.append(event)
    return emitted


class TestCapture:
    """done 帧携带服务端联网工具的原始 item"""

    async def test_done_carries_items_without_index(self, monkeypatch):
        """终止帧带回 item，并剥掉聚合器留下的 `index` 键"""
        item = _search_item()
        _install_agent(
            monkeypatch,
            [
                {"event": "on_chat_model_start", "run_id": "r1"},
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {
                        "output": AIMessage(
                            content=[item, {"type": "text", "text": "回答", "index": 1}]
                        )
                    },
                },
            ],
        )

        emitted = await _collect()
        done = next(event for event in emitted if event["type"] == "done")
        assert done["data"]["server_tool_items"] == [_captured(item)]
        assert "index" not in done["data"]["server_tool_items"][0]

    async def test_duplicate_ids_captured_once(self, monkeypatch):
        """同一 id 的 item 在多个 model run 里重复出现，只保留第一条"""
        item = _search_item()
        _install_agent(
            monkeypatch,
            [
                {"event": "on_chat_model_start", "run_id": "r1"},
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage(content=[item])},
                },
                {"event": "on_chat_model_start", "run_id": "r2"},
                {
                    "event": "on_chat_model_end",
                    "run_id": "r2",
                    "data": {
                        "output": AIMessage(
                            content=[item, {"type": "text", "text": "最终回答"}]
                        )
                    },
                },
            ],
        )

        emitted = await _collect()
        done = next(event for event in emitted if event["type"] == "done")
        assert [entry["id"] for entry in done["data"]["server_tool_items"]] == [
            item["id"]
        ]


class TestPersistence:
    """落库：助手消息保存 item，供后续回合原样回传上游"""

    async def test_route_persists_items_to_chat_message(
        self, client, student, monkeypatch
    ):
        """路由把 done 帧的 item 写进助手消息"""
        from app.database.models import ChatMessage
        from app.database.session import async_session
        from app.routers import chat as chat_router
        from app.services import chat_title_service

        item = _captured(_search_item(item_id="srvtoolu_p_1"))

        async def fake_run_stream(messages, **kwargs):
            """只回一轮带服务端联网 item 的流"""
            yield {"type": "token", "data": {"text": "回答"}}
            yield {
                "type": "done",
                "data": {"reasoning_seconds": None, "server_tool_items": [item]},
            }

        async def fake_title(content: str) -> str:
            return "联网工具落库"

        async def fake_clear(cls, session_id):
            return None

        monkeypatch.setattr(
            chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
        )
        monkeypatch.setattr(
            chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
        )
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        try:
            response = client.post(
                "/api/v1/chat/messages",
                json={"session_id": session_id, "content": "查一下最近的消息"},
                headers=student,
            )
            assert response.status_code == 200

            async with async_session() as session:
                rows = (
                    (
                        await session.execute(
                            select(ChatMessage).where(
                                ChatMessage.session_id == session_id,
                                ChatMessage.role == "assistant",
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                stored = [row.server_tool_items for row in rows]

            assert len(stored) == 1
            assert stored[0] == [item]
            # 回归绊线：signature 泄进 SSE 后，前端与日志都能拿到可回传的加密 blob
            assert "signature" not in response.text
            assert "server_tool_items" not in response.text
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


class _BlockChunk:
    """只带内容块的流式分片；聚合器把 `web_search_call` 放在 content 里"""

    def __init__(self, content: list):
        self.content = content
        self.additional_kwargs = {}
        self.tool_call_chunks = []


class TestTimeline:
    """服务端工具进入过程时间线：终态步骤与确定性摘要"""

    def test_summary_search(self):
        """检索项摘要只取前三个检索词"""
        from app.services.agent_service import _server_tool_step

        step = _server_tool_step(_search_item())
        assert step == {
            "tool": "deepseek_web_search",
            "status": "done",
            "summary": "搜索：厦门大学 图书馆",
        }

    def test_summary_read_link(self):
        """读链接项映射到 `deepseek_read_url`，不带 `kind` 时也按检索处理"""
        from app.services.agent_service import _server_tool_step

        item = {
            "type": "web_search_call",
            "id": "srvtoolu_rl_1",
            "status": "completed",
            "kind": "read_link",
            "action": {"type": "read_link", "url": "https://example.com/a"},
        }
        step = _server_tool_step(item)
        assert step["tool"] == "deepseek_read_url"
        assert step["summary"] == "阅读链接：https://example.com/a"

    def test_summary_open_page_and_find(self):
        """打开网页与页内查找各自成句"""
        from app.services.agent_service import _server_tool_step

        opened = _server_tool_step(
            {
                "kind": "deep_search",
                "status": "completed",
                "action": {"type": "open_page", "url": "https://x"},
            }
        )
        assert opened["summary"] == "打开网页：https://x"
        found = _server_tool_step(
            {
                "kind": "deep_search",
                "status": "completed",
                "action": {
                    "type": "find_in_page",
                    "url": "https://x",
                    "pattern": "330",
                },
            }
        )
        assert found["summary"] == "页内查找：330"

    def test_failed_status(self):
        """非 completed 一律记为失败，时间线不能一直转圈"""
        from app.services.agent_service import _server_tool_step

        assert _server_tool_step(_search_item(status="failed"))["status"] == "failed"

    def test_summary_is_bounded(self):
        """摘要进入时间线与落库，超长必须截断"""
        from app.services.agent_service import _server_tool_step

        item = _search_item()
        item["action"] = {"type": "search", "queries": ["很长的检索词" * 40]}
        assert len(_server_tool_step(item)["summary"]) == 120

    async def test_stream_emits_terminal_tool_call(self, monkeypatch):
        """流式分片里的 `web_search_call` 块转成终态 tool_call，且不触发工具轮撤回"""
        item = _search_item()
        _install_agent(
            monkeypatch,
            [
                {"event": "on_chat_model_start", "run_id": "r1"},
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _BlockChunk([item])},
                },
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage(content="回答")},
                },
            ],
        )

        emitted = await _collect()
        calls = [event for event in emitted if event["type"] == "tool_call"]
        assert calls == [
            {
                "type": "tool_call",
                "data": {
                    "tool": "deepseek_web_search",
                    "status": "done",
                    "summary": "搜索：厦门大学 图书馆",
                },
            }
        ]
        # 回归绊线：块被误判成工具调用信号时，这里会多一个 token_reset 并吞掉回答
        assert not [event for event in emitted if event["type"] == "token_reset"]
        assert (
            "".join(
                event["data"]["text"] for event in emitted if event["type"] == "token"
            )
            == "回答"
        )


class TestTimelinePersistence:
    """路由按终态落库，不等待永远不来的 `tool_result`"""

    async def test_route_persists_terminal_step(self, client, student, monkeypatch):
        """终态 tool_call 同时进 `process_steps` 与 `tool_steps`"""
        from app.database.models import ChatMessage
        from app.database.session import async_session
        from app.routers import chat as chat_router

        step = {
            "tool": "deepseek_web_search",
            "status": "done",
            "summary": "搜索：厦门大学 图书馆",
        }

        async def fake_run_stream(messages, **kwargs):
            """只发一个终态工具步骤与一段回答"""
            yield {"type": "tool_call", "data": step}
            yield {"type": "token", "data": {"text": "回答"}}
            yield {"type": "done", "data": {"reasoning_seconds": None}}

        async def fake_clear(cls, session_id):
            return None

        monkeypatch.setattr(
            chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
        )
        monkeypatch.setattr(
            chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
        )

        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        try:
            response = client.post(
                "/api/v1/chat/messages",
                json={"session_id": session_id, "content": "查一下最新消息"},
                headers=student,
            )
            assert response.status_code == 200

            async with async_session() as session:
                row = (
                    await session.execute(
                        select(ChatMessage).where(
                            ChatMessage.session_id == session_id,
                            ChatMessage.role == "assistant",
                        )
                    )
                ).scalar_one()

            assert row.process_steps == [{"type": "tool", "call": step}]
            assert row.tool_steps == [step]
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


class TestContract:
    """列、迁移与响应边界"""

    def test_model_declares_the_column(self):
        from app.database.models import ChatMessage

        assert "server_tool_items" in ChatMessage.__table__.columns

    def test_migration_covers_server_tool_items(self):
        """存量库补列；漏掉时首次写入助手消息静默失败"""
        import pathlib

        from app.database import session as session_module

        source = pathlib.Path(session_module.__file__).read_text(encoding="utf-8")
        assert "chat_messages ADD COLUMN server_tool_items" in source

    def test_response_does_not_expose_items(self):
        """signature 只回传上游，不下发前端"""
        from app.schemas.chat import MessageResponse

        assert "server_tool_items" not in MessageResponse.model_fields


class TestReplay:
    """多轮回传：落库 item 拼回助手 content 块，随下一轮请求原样出站"""

    def test_replay_builds_content_blocks(self, monkeypatch):
        """item 按落库顺序在前，回答文本收尾"""
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        # 测试进程默认按 ollama 回放，回传用例显式切到 deepseek
        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        item = _captured(_search_item())
        item["kind"] = "read_link"
        item["action"] = {"type": "read_link", "url": "https://x"}
        item["signature"] = "sig-abc"
        messages = [
            {"role": "user", "content": "总结这个链接"},
            {"role": "assistant", "content": "回答", "server_tool_items": [item]},
            {"role": "user", "content": "再引用一句"},
        ]
        lc = _replay_messages(messages)
        assert lc[1].content[0]["signature"] == "sig-abc"
        assert lc[1].content[-1] == {"type": "text", "text": "回答"}

    def test_replay_caps_items_at_twenty(self, monkeypatch):
        """item 总数超限时丢最旧，避免多轮累积的加密网页 blob 撑大上下文"""
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        items = [
            {
                "type": "web_search_call",
                "id": f"s{i}",
                "status": "completed",
                "kind": "search",
                "action": {"type": "search", "queries": [f"q{i}"]},
            }
            for i in range(25)
        ]
        messages = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a", "server_tool_items": items},
        ]
        lc = _replay_messages(messages)
        blocks = [b for b in lc[1].content if b.get("type") == "web_search_call"]
        assert len(blocks) == 20
        assert blocks[0]["id"] == "s5"

    def test_replay_without_items_keeps_plain_string(self):
        """没有 item 的历史与旧实现逐字一致，纯文本仍是纯文本"""
        from app.services.agent_service import _replay_messages

        lc = _replay_messages([{"role": "assistant", "content": "纯文本回答"}])
        assert lc[0].content == "纯文本回答"

    def test_replay_drops_items_for_non_deepseek_provider(self, monkeypatch):
        """切到非 deepseek Provider 时按纯文本回放，工具 item 静默丢弃"""
        from app.services import agent_service

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "ollama")
        messages = [
            {"role": "user", "content": "查一下"},
            {
                "role": "assistant",
                "content": "回答",
                "server_tool_items": [_captured(_search_item())],
            },
        ]
        lc = agent_service._replay_messages(messages)
        # 回归绊线：ChatOllama 遇到 web_search_call 块会抛 ValueError，整轮历史回放失败
        assert lc[1].content == "回答"

    def test_replay_logs_dropped_items_over_limit(self, monkeypatch, caplog):
        """超限丢弃必须留痕，条数是判断上下文被裁多少的依据"""
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        items = [
            {
                "type": "web_search_call",
                "id": f"s{i}",
                "status": "completed",
                "kind": "search",
                "action": {"type": "search", "queries": [f"q{i}"]},
            }
            for i in range(25)
        ]
        messages = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a", "server_tool_items": items},
        ]
        with caplog.at_level(logging.INFO, logger="app.services.agent_service"):
            _replay_messages(messages)

        dropped = [
            record for record in caplog.records if "丢弃最旧" in record.getMessage()
        ]
        assert dropped, caplog.text
        assert "丢弃最旧 5 条" in dropped[0].getMessage()

    async def test_route_history_carries_items(self, client, student, monkeypatch):
        """第二轮请求从库里带回上一轮的 item；没有 item 的消息不带这个键"""
        from app.routers import chat as chat_router
        from app.services import chat_title_service

        item = _captured(_search_item(item_id="srvtoolu_hist_1"))
        captured: dict = {}
        turn = {"count": 0}

        async def fake_run_stream(messages, **kwargs):
            """第一轮落库 item，第二轮记录路由传入的历史"""
            turn["count"] += 1
            if turn["count"] == 1:
                yield {"type": "token", "data": {"text": "回答"}}
                yield {
                    "type": "done",
                    "data": {"reasoning_seconds": None, "server_tool_items": [item]},
                }
                return
            captured["messages"] = messages
            yield {"type": "done", "data": {"reasoning_seconds": None}}

        async def fake_title(content: str) -> str:
            return "历史回传"

        async def fake_clear(cls, session_id):
            return None

        monkeypatch.setattr(
            chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
        )
        monkeypatch.setattr(
            chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
        )
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        try:
            for content in ("第一问", "第二问"):
                response = client.post(
                    "/api/v1/chat/messages",
                    json={"session_id": session_id, "content": content},
                    headers=student,
                )
                assert response.status_code == 200

            messages = captured["messages"]
            assistant = [m for m in messages if m["role"] == "assistant"]
            assert assistant[0]["server_tool_items"] == [item]
            # 回归绊线：空值也带键时，助手判定与历史回放口径会分叉
            assert all(
                "server_tool_items" not in m for m in messages if m["role"] == "user"
            )
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    @pytest.mark.asyncio
    async def test_payload_carries_signature_before_assistant(self, monkeypatch):
        """出站 input：web_search_call 排在助手消息之前，signature 原样保留"""
        from app.services import agent_service
        from app.services.agent_service import _replay_messages
        from app.services.deepseek import DeepSeekChatOpenAI

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        seen: dict = {}

        def handler(request: httpx2.Request) -> httpx2.Response:
            seen["body"] = json.loads(request.content)
            return httpx2.Response(200, json=_completion())

        item = _captured(_search_item(item_id="srvtoolu_replay_1"))
        messages = [
            {"role": "user", "content": "查一下"},
            {"role": "assistant", "content": "回答", "server_tool_items": [item]},
            {"role": "user", "content": "再问一句"},
        ]

        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            model = DeepSeekChatOpenAI(
                model="deepseek-flash",
                api_key="sk-test",
                base_url="https://api.deepseek.com",
                use_responses_api=True,
                reasoning_effort="none",
                http_async_client=client,
            )
            await model.ainvoke(_replay_messages(messages))

        input_ = seen["body"]["input"]
        item_index = next(
            index
            for index, entry in enumerate(input_)
            if entry.get("type") == "web_search_call"
        )
        message_index = next(
            index
            for index, entry in enumerate(input_)
            if entry.get("type") == "message" and entry.get("role") == "assistant"
        )
        assert item_index < message_index
        assert input_[item_index]["signature"] == item["signature"]
        assert input_[item_index]["id"] == item["id"]

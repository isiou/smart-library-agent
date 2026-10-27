"""最终回答流式行为的回归测试。

锁住四件事：最终轮在模型结束前就开始下发；工具轮的过程正文不会进入答案；
思考时长只累计思考片段；路由收到 token_reset 时同步截断并下发来源。
"""

from __future__ import annotations

import asyncio
import json
import time

from langchain_core.messages import AIMessage

from app.services.agent_service import AgentService


class _Chunk:
    """最小流式分片：只暴露回答、思考与工具调用三个信号。"""

    def __init__(self, content: str = "", reasoning: str | None = None, tool: bool = False):
        self.content = content
        self.additional_kwargs = {"reasoning_content": reasoning} if reasoning is not None else {}
        self.tool_call_chunks = [{"name": "lookup", "args": "", "id": "call-1", "index": 0}] if tool else []


class _FakeAgent:
    def __init__(self, events: list[tuple[float, dict]], state: dict):
        self.events = events
        self.state = state

    async def astream_events(self, *args, **kwargs):
        for delay, event in self.events:
            if delay:
                await asyncio.sleep(delay)
            if event.get("event") == "on_chat_model_end":
                self.state["ended_at"] = time.monotonic()
            yield event


def _install_agent(monkeypatch, events: list[tuple[float, dict]], state: dict) -> None:
    async def fake_get_agent(cls, persona_key=None, thinking=False):
        return _FakeAgent(events, state)

    monkeypatch.setattr(AgentService, "_get_agent", classmethod(fake_get_agent))


async def _collect(events: list[tuple[float, dict]], state: dict) -> tuple[list[dict], float]:
    emitted = []
    started = time.monotonic()
    async for event in AgentService.run_stream([{"role": "user", "content": "测试问题"}]):
        if event["type"] == "token" and "first_token_at" not in state:
            state["first_token_at"] = time.monotonic()
        emitted.append(event)
    return emitted, started


async def test_final_answer_starts_before_model_end(monkeypatch):
    """首 token 必须在 end 事件之前出现，而不是等整段回答完成才喷出。"""
    state = {}
    _install_agent(
        monkeypatch,
        [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (0.0, {"event": "on_chat_model_stream", "run_id": "r1", "data": {"chunk": _Chunk("第一")}}),
            (0.05, {"event": "on_chat_model_stream", "run_id": "r1", "data": {"chunk": _Chunk("段")}}),
            (0.20, {"event": "on_chat_model_stream", "run_id": "r1", "data": {"chunk": _Chunk("完成")}}),
            (0.21, {"event": "on_chat_model_end", "run_id": "r1", "data": {"output": AIMessage(content="")}}),
        ],
        state,
    )

    emitted, _ = await _collect([], state)
    tokens = [e for e in emitted if e["type"] == "token"]
    assert tokens, "最终回答没有任何 token"
    assert "ended_at" in state
    # 第一个 token 是在 end 之前产出的；end 的具体时间由假 Agent 记录。
    assert state["first_token_at"] < state["ended_at"], "token 仍然被缓冲到模型结束"
    assert any(e["type"] == "done" for e in emitted)
    assert "".join(e["data"]["text"] for e in tokens) == "第一段完成"


async def test_tool_round_text_is_retracted_before_final_answer(monkeypatch):
    """工具轮先流出的过程文字必须通过 token_reset 撤回，不能进入最终答案。"""
    state = {}
    _install_agent(
        monkeypatch,
        [
            (0.0, {"event": "on_chat_model_start", "run_id": "tool-run"}),
            (
                0.0,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "tool-run",
                    "data": {"chunk": _Chunk("我先尝试一下")},
                },
            ),
            (
                0.20,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "tool-run",
                    "data": {"chunk": _Chunk("再试一次")},
                },
            ),
            (
                0.25,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "tool-run",
                    "data": {"chunk": _Chunk("", tool=True)},
                },
            ),
            (
                0.26,
                {
                    "event": "on_chat_model_end",
                    "run_id": "tool-run",
                    "data": {"output": {"tool_calls": [{"name": "lookup"}]}},
                },
            ),
            (0.27, {"event": "on_chat_model_start", "run_id": "final-run"}),
            (
                0.27,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "final-run",
                    "data": {"chunk": _Chunk("最终答案")},
                },
            ),
            (
                0.28,
                {
                    "event": "on_chat_model_end",
                    "run_id": "final-run",
                    "data": {"output": AIMessage(content="")},
                },
            ),
        ],
        state,
    )

    emitted, _ = await _collect([], state)
    answer = ""
    resets = []
    for event in emitted:
        if event["type"] == "token":
            answer += event["data"]["text"]
        elif event["type"] == "token_reset":
            resets.append(event["data"]["keep_chars"])
            answer = answer[: event["data"]["keep_chars"]]
    assert resets, "工具轮前缀没有触发 token_reset"
    assert answer == "最终答案"
    assert "我先尝试一下" not in answer


async def test_reasoning_seconds_excludes_answer_generation(monkeypatch):
    """思考时长只算思考段，不把最终回答生成时间算进去。"""
    state = {}
    _install_agent(
        monkeypatch,
        [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.0,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _Chunk("", reasoning="先想一想")},
                },
            ),
            (0.6, {"event": "on_chat_model_stream", "run_id": "r1", "data": {"chunk": _Chunk("答案")}}),
            (1.8, {"event": "on_chat_model_end", "run_id": "r1", "data": {"output": AIMessage(content="")}}),
        ],
        state,
    )

    emitted, _ = await _collect([], state)
    done = next(e for e in emitted if e["type"] == "done")
    # 思考约 0.6 秒，回答生成约 1.2 秒；旧实现会报 2 秒，新实现约 1 秒。
    assert done["data"]["reasoning_seconds"] == 1


async def test_end_only_answer_is_still_emitted(monkeypatch):
    """有些 provider 不给流分片，只在 end 给完整文本；不能静默丢掉。"""
    state = {}
    _install_agent(
        monkeypatch,
        [
            (0.0, {"event": "on_chat_model_start", "run_id": "r1"}),
            (
                0.01,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage(content="完整回答")},
                },
            ),
        ],
        state,
    )

    emitted, _ = await _collect([], state)
    assert "".join(e["data"]["text"] for e in emitted if e["type"] == "token") == "完整回答"


def test_route_forwards_token_reset_and_sources_before_tokens(client, monkeypatch):
    """路由要提前发 sources，并把 token_reset 转发给前端；最终 full_response 不含前缀。"""
    from app.routers import chat as chat_router
    from app.utils.context import get_sources_collector

    async def fake_run_stream(messages, **kwargs):
        collector = get_sources_collector()
        assert collector is not None
        collector.add(
            [
                {
                    "index": 1,
                    "entry_id": 7,
                    "title": "借阅规则",
                    "score": 0.9,
                    "source": "pdf",
                    "category": "规则",
                }
            ]
        )
        yield {"type": "tool_result", "data": {"tool": "search_knowledge_base", "content": "[参考 1] 规则"}}
        yield {"type": "token", "data": {"text": "工具轮前缀"}}
        yield {"type": "token_reset", "data": {"keep_chars": 0}}
        yield {"type": "token", "data": {"text": "最终答案"}}
        yield {"type": "done", "data": {"reasoning_seconds": None}}

    async def fake_clear(cls, session_id):
        return None

    monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
    monkeypatch.setattr(chat_router.AgentService, "clear_session_state", classmethod(fake_clear))

    response = client.post(
        "/api/v1/chat/messages",
        json={"session_id": "guest-stream-reset-0001", "content": "测试"},
    )
    assert response.status_code == 200

    frames: list[tuple[str, dict]] = []
    for block in response.text.split("\n\n"):
        event = payload = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                payload = json.loads(line[len("data: ") :])
        if event:
            frames.append((event, payload))

    events = [name for name, _ in frames]
    assert "sources" in events
    assert events.index("sources") < events.index("token")
    assert "token_reset" in events
    assert dict(frames)["done"]["full_response"] == "最终答案"

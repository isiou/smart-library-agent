"""最终回答的流式行为：首 token、工具轮撤回与思考时长"""

from __future__ import annotations

import asyncio
import json
import time

from langchain_core.messages import AIMessage

from app.services.agent_service import AgentService


class _Chunk:
    """最小流式分片：只暴露回答、思考与工具调用三个信号"""

    def __init__(
        self, content: str = "", reasoning: str | None = None, tool: bool = False
    ):
        self.content = content
        self.additional_kwargs = (
            {"reasoning_content": reasoning} if reasoning is not None else {}
        )
        self.tool_call_chunks = (
            [{"name": "lookup", "args": "", "id": "call-1", "index": 0}] if tool else []
        )


class _FakeAgent:
    """按延迟回放事件的 Agent 替身"""

    def __init__(self, events: list[tuple[float, dict]], state: dict):
        self.events = events
        self.state = state

    async def astream_events(self, *args, **kwargs):
        """按预设延迟逐个发出事件"""
        for delay, event in self.events:
            if delay:
                await asyncio.sleep(delay)
            if event.get("event") == "on_chat_model_end":
                self.state["ended_at"] = time.monotonic()
            yield event


def _install_agent(monkeypatch, events: list[tuple[float, dict]], state: dict) -> None:
    """把假 Agent 安装进 AgentService"""

    async def fake_get_agent(cls, persona_key=None, thinking=False, server_web=False):
        """返回假 Agent 的工厂桩"""
        return _FakeAgent(events, state)

    monkeypatch.setattr(AgentService, "_get_agent", classmethod(fake_get_agent))


async def _collect(
    events: list[tuple[float, dict]], state: dict, **kwargs
) -> tuple[list[dict], float]:
    """收集 run_stream 事件并记录首 token 时间"""
    emitted = []
    started = time.monotonic()
    async for event in AgentService.run_stream(
        [{"role": "user", "content": "测试问题"}], **kwargs
    ):
        if event["type"] == "token" and "first_token_at" not in state:
            state["first_token_at"] = time.monotonic()
        emitted.append(event)
    return emitted, started


async def test_final_answer_starts_before_model_end(monkeypatch):
    """首 token 在模型 end 事件之前下发"""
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
                    "data": {"chunk": _Chunk("第一")},
                },
            ),
            (
                0.05,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _Chunk("段")},
                },
            ),
            (
                0.20,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _Chunk("完成")},
                },
            ),
            (
                0.21,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage(content="")},
                },
            ),
        ],
        state,
    )

    emitted, _ = await _collect([], state)
    tokens = [e for e in emitted if e["type"] == "token"]
    assert tokens, "最终回答没有任何 token"
    assert "ended_at" in state
    # 第一个 token 是在 end 之前产出的；end 的具体时间由假 Agent 记录
    assert state["first_token_at"] < state["ended_at"], "token 仍然被缓冲到模型结束"
    assert any(e["type"] == "done" for e in emitted)
    assert "".join(e["data"]["text"] for e in tokens) == "第一段完成"


async def test_tool_round_text_is_retracted_before_final_answer(monkeypatch):
    """工具轮的过程文字经 token_reset 撤回，不进最终答案"""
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
    """思考时长只计思考段，不含回答生成时间"""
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
            (
                0.6,
                {
                    "event": "on_chat_model_stream",
                    "run_id": "r1",
                    "data": {"chunk": _Chunk("答案")},
                },
            ),
            (
                1.8,
                {
                    "event": "on_chat_model_end",
                    "run_id": "r1",
                    "data": {"output": AIMessage(content="")},
                },
            ),
        ],
        state,
    )

    emitted, _ = await _collect([], state, deep_think=True)
    done = next(e for e in emitted if e["type"] == "done")
    # 思考约 0.6 秒、回答生成约 1.2 秒，时长应取整为 1 秒
    assert done["data"]["reasoning_seconds"] == 1


async def test_end_only_answer_is_still_emitted(monkeypatch):
    """只在 end 给出完整文本回答时也要下发"""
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
    assert (
        "".join(e["data"]["text"] for e in emitted if e["type"] == "token")
        == "完整回答"
    )


def test_route_forwards_token_reset_and_sources_before_tokens(client, monkeypatch):
    """路由提前发 sources 并转发 token_reset，full_response 不含前缀"""
    from app.routers import chat as chat_router
    from app.utils.context import get_sources_collector

    async def fake_run_stream(messages, **kwargs):
        """发出来源、撤回与最终答案的流式桩"""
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
        yield {
            "type": "tool_result",
            "data": {"tool": "search_knowledge_base", "content": "[参考 1] 规则"},
        }
        yield {"type": "token", "data": {"text": "工具轮前缀"}}
        yield {"type": "token_reset", "data": {"keep_chars": 0}}
        yield {"type": "token", "data": {"text": "最终答案"}}
        yield {"type": "done", "data": {"reasoning_seconds": None}}

    async def fake_clear(cls, session_id):
        """checkpoint 清理桩"""
        return None

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
    monkeypatch.setattr(
        chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
    )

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


async def test_route_closes_local_tool_step_by_result(client, student, monkeypatch):
    """本地工具先发 running，再由 `tool_result` 收口"""
    from sqlalchemy import select

    from app.database.models import ChatMessage
    from app.database.session import async_session
    from app.routers import chat as chat_router

    async def fake_run_stream(messages, **kwargs):
        """回放一轮本地工具调用与结果"""
        yield {
            "type": "tool_call",
            "data": {"tool": "search_books", "args": {"q": "三体"}},
        }
        yield {
            "type": "tool_result",
            "data": {"tool": "search_books", "content": "- 《三体》\n- 《球状闪电》"},
        }
        yield {"type": "token", "data": {"text": "答案"}}
        yield {"type": "done", "data": {"reasoning_seconds": None}}

    async def fake_clear(cls, session_id):
        """checkpoint 清理桩"""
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
            json={"session_id": session_id, "content": "查一下三体"},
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

        step = {"tool": "search_books", "status": "done", "summary": "找到 2 条结果"}
        # 回归绊线：把 tool_call 一律当终态会留下 running 步骤，并重复追加一条工具记录
        assert row.process_steps == [{"type": "tool", "call": step}]
        assert row.tool_steps == [step]
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_route_sets_current_question_for_whole_turn(client, monkeypatch):
    """路由在流式期间把本轮用户问题写进 current_question，回合结束后复原"""
    from app.routers import chat as chat_router
    from app.utils.context import current_question

    question = "最近有什么科幻新书"
    during: list[str] = []
    tail: list[str] = []

    async def fake_run_stream(messages, **kwargs):
        """记录流式期间与收尾前的原始问题值的流式桩"""
        during.append(current_question.get())
        yield {"type": "token", "data": {"text": "答案"}}
        yield {"type": "done", "data": {"reasoning_seconds": None}}
        tail.append(current_question.get())

    async def fake_clear(cls, session_id):
        """checkpoint 清理桩"""
        return None

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
    monkeypatch.setattr(
        chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
    )

    response = client.post(
        "/api/v1/chat/messages",
        json={"session_id": "guest-question-context-0001", "content": question},
    )
    assert response.status_code == 200

    # 回归绊线：删掉路由的 set 行后这里拿到空串，检索只能退回 query，原问题静默丢失
    assert during == [question]
    assert tail == [question]
    assert current_question.get() == ""

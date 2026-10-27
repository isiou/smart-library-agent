"""思考与工具的交错时间线必须随消息落库。

只保存 `reasoning` 聚合正文和 `tool_steps` 列表时，刷新后的过程时间线会把所有
工具统一排到最后，用户看不到“思考—工具—再思考”的真实顺序。路由在收口时把
`process_steps`（按 SSE 到达顺序）一起写入，历史回放据此恢复位置。
"""

from __future__ import annotations


async def test_process_steps_preserve_interleaving(client, student, monkeypatch):
    from app.routers import chat as chat_router
    from app.services import chat_title_service

    async def fake_run_stream(messages, **kwargs):
        # 签名用 **kwargs：路由以后新增参数时，不能因 TypeError 被吞成失败帧。
        yield {"type": "reasoning", "data": {"text": "先判断方向。"}}
        yield {"type": "tool_call", "data": {"tool": "search_books", "args": "人工智能"}}
        yield {
            "type": "tool_result",
            "data": {"tool": "search_books", "content": "- 《测试书》 作者: 测试作者"},
        }
        yield {"type": "reasoning", "data": {"text": "再补馆藏位置。"}}
        yield {"type": "tool_call", "data": {"tool": "get_book_location", "args": "TP123"}}
        yield {
            "type": "tool_result",
            "data": {"tool": "get_book_location", "content": "《测试书》位于三楼"},
        }
        yield {"type": "token", "data": {"text": "推荐结果如下。"}}
        yield {"type": "done", "data": {}}

    async def fake_title(content: str) -> str:
        return "过程顺序验证"

    monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
    monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    created = client.post("/api/v1/chat/sessions", json={}, headers=student)
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    try:
        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": session_id, "content": "帮我找书"},
            headers=student,
        )
        assert response.status_code == 200, response.text

        history = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=student)
        assert history.status_code == 200, history.text
        assistant = [message for message in history.json() if message["role"] == "assistant"]
        assert len(assistant) == 1
        message = assistant[0]

        assert message["process_steps"] == [
            {"type": "reasoning", "text": "先判断方向。"},
            {
                "type": "tool",
                "call": {"tool": "search_books", "status": "done", "summary": "找到 1 条结果"},
            },
            {"type": "reasoning", "text": "再补馆藏位置。"},
            {
                "type": "tool",
                "call": {"tool": "get_book_location", "status": "done", "summary": "已完成"},
            },
        ]
        # 旧的扁平列表保持兼容；它不再决定过程时间线的位置。
        assert [step["tool"] for step in message["tool_steps"]] == [
            "search_books",
            "get_book_location",
        ]
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_failed_tool_summary_is_marked():
    from app.routers.chat import _tool_result_status

    assert _tool_result_status("在线目录检索失败") == "failed"
    assert _tool_result_status("在线目录请求超时") == "failed"
    assert _tool_result_status("本次未能完成") == "failed"
    assert _tool_result_status("找到 1 条结果") == "done"


def test_openapi_exposes_process_steps(client):
    spec = client.get("/openapi.json").json()
    props = spec["components"]["schemas"]["MessageResponse"]["properties"]
    assert "process_steps" in props

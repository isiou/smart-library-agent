"""思考与工具的交错时间线按 SSE 到达顺序落库，历史回放据此恢复位置"""

from __future__ import annotations


async def test_process_steps_preserve_interleaving(client, student, monkeypatch):
    """process_steps 保留思考与工具的交错顺序"""
    from app.routers import chat as chat_router
    from app.services import chat_title_service

    async def fake_run_stream(messages, **kwargs):
        """交替发出思考与工具事件的流式桩"""
        # 签名用 **kwargs：路由以后新增参数时，不能因 TypeError 被吞成失败帧
        yield {"type": "reasoning", "data": {"text": "先判断方向。"}}
        yield {
            "type": "tool_call",
            "data": {"tool": "search_books", "args": "人工智能"},
        }
        yield {
            "type": "tool_result",
            "data": {"tool": "search_books", "content": "- 《测试书》 作者: 测试作者"},
        }
        yield {"type": "reasoning", "data": {"text": "再补馆藏位置。"}}
        yield {
            "type": "tool_call",
            "data": {"tool": "get_book_location", "args": "TP123"},
        }
        yield {
            "type": "tool_result",
            "data": {"tool": "get_book_location", "content": "《测试书》位于三楼"},
        }
        yield {"type": "token", "data": {"text": "推荐结果如下。"}}
        yield {"type": "done", "data": {}}

    async def fake_title(content: str) -> str:
        """返回固定标题的桩"""
        return "过程顺序验证"

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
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

        history = client.get(
            f"/api/v1/chat/sessions/{session_id}/messages", headers=student
        )
        assert history.status_code == 200, history.text
        assistant = [
            message for message in history.json() if message["role"] == "assistant"
        ]
        assert len(assistant) == 1
        message = assistant[0]

        assert message["process_steps"] == [
            {"type": "reasoning", "text": "先判断方向。"},
            {
                "type": "tool",
                "call": {
                    "tool": "search_books",
                    "status": "done",
                    "summary": "找到 1 条结果",
                },
            },
            {"type": "reasoning", "text": "再补馆藏位置。"},
            {
                "type": "tool",
                "call": {
                    "tool": "get_book_location",
                    "status": "done",
                    "summary": "已完成",
                },
            },
        ]
        # 旧的扁平列表保持兼容；它不再决定过程时间线的位置
        assert [step["tool"] for step in message["tool_steps"]] == [
            "search_books",
            "get_book_location",
        ]
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_failed_tool_summary_is_marked():
    """失败类工具结果被标记为 failed"""
    from app.routers.chat import _tool_result_status

    assert _tool_result_status("在线目录检索失败") == "failed"
    assert _tool_result_status("在线目录请求超时") == "failed"
    assert _tool_result_status("本次未能完成") == "failed"
    assert _tool_result_status("找到 1 条结果") == "done"


def test_openapi_exposes_process_steps(client):
    """MessageResponse 暴露 process_steps 字段"""
    spec = client.get("/openapi.json").json()
    props = spec["components"]["schemas"]["MessageResponse"]["properties"]
    assert "process_steps" in props

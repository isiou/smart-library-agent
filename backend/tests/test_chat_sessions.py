"""会话历史的 limit 读取与删除全部会话的批量删除行为"""

from __future__ import annotations

import asyncio
import sys

import pytest


def _make_session(client, headers) -> str:
    """创建空会话并返回 id"""
    resp = client.post("/api/v1/chat/sessions", json={}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _run_async(coro):
    """按平台选择事件循环运行协程"""
    # 与 conftest 同款：Windows 上多次 asyncio.run 需要 SelectorEventLoop
    kwargs = (
        {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    )
    return asyncio.run(coro, **kwargs)


def _insert_messages(session_id: str, contents: list[str]) -> None:
    """绕过 SSE 直接落消息行：这里只测读取端点的查询行为，不依赖模型替身"""

    from app.database.models import ChatMessage
    from app.database.session import async_session

    async def run() -> None:
        """批量插入消息的协程"""
        async with async_session() as session:
            # 同一秒写入的消息靠 (created_at, id) 次序定序，插入顺序即读取顺序
            session.add_all(
                ChatMessage(session_id=session_id, role="user", content=content)
                for content in contents
            )
            await session.commit()

    _run_async(run())


class TestMessagesLimit:
    """历史消息端点的 limit 参数契约"""

    def test_default_returns_all_chronologically(self, client, student):
        """默认全量返回消息并按时间正序"""
        session_id = _make_session(client, student)
        try:
            _insert_messages(session_id, ["第一条", "第二条", "第三条"])
            resp = client.get(
                f"/api/v1/chat/sessions/{session_id}/messages", headers=student
            )
            assert resp.status_code == 200, resp.text
            assert [m["content"] for m in resp.json()] == ["第一条", "第二条", "第三条"]
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    def test_limit_returns_latest_chronologically(self, client, student):
        """传 limit 取最近 N 条，返回顺序仍是时间正序，回放逻辑不用跟着改"""
        session_id = _make_session(client, student)
        try:
            _insert_messages(session_id, ["第一条", "第二条", "第三条", "第四条"])
            resp = client.get(
                f"/api/v1/chat/sessions/{session_id}/messages",
                params={"limit": 2},
                headers=student,
            )
            assert resp.status_code == 200, resp.text
            assert [m["content"] for m in resp.json()] == ["第三条", "第四条"]
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    @pytest.mark.parametrize("limit", ["0", "501"])
    def test_limit_out_of_range_is_422(self, client, student, limit):
        """超出范围的 limit 返回 422"""
        resp = client.get(
            "/api/v1/chat/sessions/nonexistent000/messages",
            params={"limit": limit},
            headers=student,
        )
        # 校验发生在会话存在性检查之前：拿到 422 而不是 404 才证明是 limit 被拒
        assert resp.status_code == 422, resp.text


class TestDeleteAllSessions:
    """删除全部会话与逐会话的 checkpoint 清理"""

    def test_delete_all_removes_messages_and_sessions(
        self, client, student, monkeypatch
    ):
        """删除全部会话后消息表与会话表都不留该用户的行；checkpoint 清理仍逐会话执行"""
        from sqlalchemy import select

        from app.database.models import ChatMessage, ChatSession
        from app.database.session import async_session
        from app.routers import chat as chat_router

        cleared: list[str] = []

        async def fake_clear(cls, thread_id):
            """记录 thread_id 的 checkpoint 清理桩"""
            cleared.append(thread_id)

        monkeypatch.setattr(
            chat_router.AgentService, "clear_session_state", classmethod(fake_clear)
        )

        # 先清一次存量，保证 count 的断言不依赖本文件之外的运行顺序
        prior = client.delete("/api/v1/chat/sessions", headers=student)
        assert prior.status_code == 200, prior.text

        first = _make_session(client, student)
        second = _make_session(client, student)
        _insert_messages(first, ["第一条", "第二条"])
        _insert_messages(second, ["第三条"])

        resp = client.delete("/api/v1/chat/sessions", headers=student)
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"deleted": True, "count": 2, "checkpoints_failed": 0}

        # thread_id 形如 user:<id>:<session_id>；每个被删会话都要有自己的收尾
        user_id = cleared[0].split(":")[1]
        assert {tid.split(":")[-1] for tid in cleared} == {first, second}

        async def run():
            """读取剩余消息与会话的协程"""
            async with async_session() as session:
                messages = (
                    (
                        await session.execute(
                            select(ChatMessage).where(
                                ChatMessage.session_id.in_([first, second])
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                sessions = (
                    (
                        await session.execute(
                            select(ChatSession).where(
                                ChatSession.user_id == int(user_id)
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                return messages, sessions

        messages, sessions = _run_async(run())
        assert messages == []
        assert sessions == []

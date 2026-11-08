"""会话管理：重命名、置顶、批量删除、排序与越权隔离。"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime

from sqlalchemy import select


def _run_async(coro):
    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return asyncio.run(coro, **kwargs)


def _create(client, headers, title: str = "测试会话") -> str:
    resp = client.post("/api/v1/chat/sessions", json={"title": title}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _set_updated_at(session_id: str, value: datetime) -> None:
    from app.database.models import ChatSession
    from app.database.session import async_session

    async def run() -> None:
        async with async_session() as session:
            row = (
                await session.execute(select(ChatSession).where(ChatSession.id == session_id))
            ).scalar_one()
            row.updated_at = value
            await session.commit()

    _run_async(run())


def test_session_list_returns_pinned_field(client, student):
    session_id = _create(client, student)
    try:
        resp = client.get("/api/v1/chat/sessions", headers=student)
        assert resp.status_code == 200, resp.text
        session = next(item for item in resp.json() if item["id"] == session_id)
        assert session["pinned"] is False
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_rename_session_preserves_updated_at(client, student):
    session_id = _create(client, student)
    try:
        _set_updated_at(session_id, datetime(2020, 1, 1, 12, 0))
        resp = client.patch(
            f"/api/v1/chat/sessions/{session_id}",
            json={"title": "  重命名后的标题  "},
            headers=student,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["title"] == "重命名后的标题"
        assert body["updated_at"].startswith("2020-01-01T12:00:00")
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_rename_rejects_empty_title(client, student):
    session_id = _create(client, student)
    try:
        resp = client.patch(
            f"/api/v1/chat/sessions/{session_id}",
            json={"title": "   "},
            headers=student,
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_pin_moves_session_to_top(client, student):
    older = _create(client, student, "旧会话")
    newer = _create(client, student, "新会话")
    try:
        resp = client.patch(f"/api/v1/chat/sessions/{older}", json={"pinned": True}, headers=student)
        assert resp.status_code == 200, resp.text
        assert resp.json()["pinned"] is True

        items = client.get("/api/v1/chat/sessions", headers=student).json()
        ids = [item["id"] for item in items]
        assert ids[0] == older
        assert ids.index(older) < ids.index(newer)
    finally:
        for session_id in (older, newer):
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_batch_pin_and_delete(client, student):
    first = _create(client, student, "批量一")
    second = _create(client, student, "批量二")
    try:
        pinned = client.post(
            "/api/v1/chat/sessions/batch-pin",
            json={"session_ids": [first, second], "pinned": True},
            headers=student,
        )
        assert pinned.status_code == 200, pinned.text
        assert pinned.json()["updated"] == 2

        items = client.get("/api/v1/chat/sessions", headers=student).json()
        by_id = {item["id"]: item for item in items}
        assert by_id[first]["pinned"] is True
        assert by_id[second]["pinned"] is True

        deleted = client.post(
            "/api/v1/chat/sessions/batch-delete",
            json={"session_ids": [first, second]},
            headers=student,
        )
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["count"] == 2
        remaining = {item["id"] for item in client.get("/api/v1/chat/sessions", headers=student).json()}
        assert first not in remaining
        assert second not in remaining
    finally:
        for session_id in (first, second):
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


def test_cannot_modify_another_users_session(client, student, admin):
    session_id = _create(client, student, "学生会话")
    try:
        rename = client.patch(
            f"/api/v1/chat/sessions/{session_id}",
            json={"title": "管理员改名"},
            headers=admin,
        )
        assert rename.status_code == 404

        pinned = client.post(
            "/api/v1/chat/sessions/batch-pin",
            json={"session_ids": [session_id], "pinned": True},
            headers=admin,
        )
        assert pinned.status_code == 200
        assert pinned.json()["updated"] == 0

        deleted = client.post(
            "/api/v1/chat/sessions/batch-delete",
            json={"session_ids": [session_id]},
            headers=admin,
        )
        assert deleted.status_code == 200
        assert deleted.json()["count"] == 0

        items = client.get("/api/v1/chat/sessions", headers=student).json()
        assert any(item["id"] == session_id for item in items)
    finally:
        client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

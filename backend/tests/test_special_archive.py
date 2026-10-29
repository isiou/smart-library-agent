"""
特藏归档 / 恢复：管理端可见，公开检索仍被过滤
"""

from __future__ import annotations

import pytest

from app.routers import special_collection as special_router


def _headers(client, user: str) -> dict:
    response = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def offline_index(monkeypatch):
    monkeypatch.setattr(special_router.scs, "index_item", lambda item: 0)


def test_archive_status_controls_visibility_and_can_be_restored(client, offline_index):
    admin = _headers(client, "admin")
    student = _headers(client, "student1")
    created = client.post(
        "/api/v1/special-collections",
        json={"title": "归档契约测试", "collection_type": "other", "content": "正文"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    try:
        archived = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "archived", "reason": "测试归档"},
            headers=admin,
        )
        assert archived.status_code == 200, archived.text
        assert archived.json()["status"] == "archived"
        assert archived.json()["archive_reason"] == "测试归档"
        assert archived.json()["archived_at"]

        admin_archived = client.get(
            "/api/v1/special-collections/search",
            params={"status": "archived", "q": "归档契约"},
            headers=admin,
        )
        assert any(row["id"] == item_id for row in admin_archived.json()["items"])

        admin_active = client.get(
            "/api/v1/special-collections/search",
            params={"q": "归档契约"},
            headers=admin,
        )
        assert all(row["id"] != item_id for row in admin_active.json()["items"])

        student_archived = client.get(
            "/api/v1/special-collections/search",
            params={"status": "archived", "q": "归档契约"},
            headers=student,
        )
        assert all(row["id"] != item_id for row in student_archived.json()["items"])

        restored = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "completed"},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["status"] == "completed"
        assert restored.json()["archived_at"] is None
        assert restored.json()["archive_reason"] is None
    finally:
        client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)

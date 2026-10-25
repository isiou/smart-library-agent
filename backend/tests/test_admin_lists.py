"""管理端列表分页契约与最后一个管理员保护。"""

from __future__ import annotations

import pytest


def _headers(client, user: str) -> dict:
    resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_admin_lists_return_pagination_envelope(client):
    admin = _headers(client, "admin")
    for path in ("/api/v1/admin/books", "/api/v1/admin/users", "/api/v1/admin/borrowing"):
        resp = client.get(path, headers=admin)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) >= {"items", "total", "page", "size"}
        assert isinstance(body["items"], list)


def test_cannot_demote_last_admin(client):
    admin = _headers(client, "admin")
    users = client.get("/api/v1/admin/users?size=200", headers=admin).json()["items"]
    if sum(1 for u in users if u["role"] == "admin") > 1:
        pytest.skip("测试库里有多个管理员，无法验证最后一个管理员的保护")
    me = next(u for u in users if u["username"] == "admin")
    resp = client.put(
        f"/api/v1/admin/users/{me['id']}",
        json={"role": "student"},
        headers=admin,
    )
    assert resp.status_code == 400
    assert "最后一个管理员" in resp.json()["detail"]

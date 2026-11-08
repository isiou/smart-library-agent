"""个人资料端点：登录响应字段、读取、部分更新与校验。"""

from __future__ import annotations


def _login(client, username: str = "student1") -> dict:
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "123456"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _restore(client, headers: dict, profile: dict) -> None:
    payload = {
        "full_name": profile.get("full_name"),
        "department": profile.get("department"),
        "major": profile.get("major"),
        "grade": profile.get("grade"),
    }
    client.patch("/api/v1/auth/me", json=payload, headers=headers)


def test_login_includes_profile_fields(client):
    body = _login(client)
    user = body["user"]
    assert {"id", "username", "full_name", "role", "department", "major", "grade"} <= set(user)


def test_get_me_requires_login(client):
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401


def test_patch_me_updates_trims_and_clears(client, student):
    original = client.get("/api/v1/auth/me", headers=student).json()
    try:
        resp = client.patch(
            "/api/v1/auth/me",
            json={
                "full_name": "  测试读者  ",
                "department": " 信息科学与技术学院 ",
                "major": " 软件工程 ",
                "grade": " 2024级 ",
            },
            headers=student,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["full_name"] == "测试读者"
        assert body["department"] == "信息科学与技术学院"
        assert body["major"] == "软件工程"
        assert body["grade"] == "2024级"

        cleared = client.patch("/api/v1/auth/me", json={"major": "   "}, headers=student)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["major"] is None
    finally:
        _restore(client, student, original)


def test_patch_me_rejects_unknown_field(client, student):
    resp = client.patch("/api/v1/auth/me", json={"email": "x@example.com"}, headers=student)
    assert resp.status_code == 422


def test_patch_me_rejects_too_long(client, student):
    resp = client.patch("/api/v1/auth/me", json={"full_name": "x" * 101}, headers=student)
    assert resp.status_code == 422

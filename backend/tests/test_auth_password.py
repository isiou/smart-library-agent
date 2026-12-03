"""自助改密端点 `POST /api/v1/auth/password` 的契约与令牌吊销语义"""

# 用例必须自建专属账号，改动公共账号口令会让同会话后续用例登录失败

from __future__ import annotations

import logging
import uuid


def _create_user(client, admin: dict, *, role: str = "student") -> tuple[str, str]:
    """建一个一次性账号，返回 `(username, 初始密码)`"""
    username = f"pwtest_{uuid.uuid4().hex[:10]}"
    resp = client.post(
        "/api/v1/admin/users",
        json={"username": username, "password": "oldpass123", "role": role},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    return username, "oldpass123"


def _login(client, username: str, password: str):
    """发送登录请求并返回响应"""
    return client.post(
        "/api/v1/auth/login", data={"username": username, "password": password}
    )


def _headers(token: str) -> dict:
    """由 token 构造认证请求头"""
    return {"Authorization": f"Bearer {token}"}


def _get_token(client, username: str, password: str) -> str:
    """登录并返回访问令牌"""
    resp = _login(client, username, password)
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_change_password_revokes_old_sessions(client, admin):
    """成功改密后：旧 token 失效、旧密码不能再登录、新密码可以"""
    username, old_password = _create_user(client, admin)
    new_password = "newpass456"

    old_token = _get_token(client, username, old_password)

    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": old_password, "new_password": new_password},
        headers=_headers(old_token),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "ok"}

    # 吊销语义与 admin 重置密码一致：token_version 自增，旧 token 立即失效
    revoked = client.get("/api/v1/borrowing/my", headers=_headers(old_token))
    assert revoked.status_code == 401, revoked.text

    assert _login(client, username, old_password).status_code == 401
    relogin = _login(client, username, new_password)
    assert relogin.status_code == 200, relogin.text
    fresh = client.get(
        "/api/v1/borrowing/my", headers=_headers(relogin.json()["access_token"])
    )
    assert fresh.status_code == 200, fresh.text


def test_wrong_old_password_keeps_account_intact(client, admin):
    """旧密码错误返回 400，且不改口令、不吊销现有会话"""
    username, old_password = _create_user(client, admin)
    token = _get_token(client, username, old_password)

    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": "wrong-pass", "new_password": "newpass456"},
        headers=_headers(token),
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "原密码不正确"

    # 现有 token 仍然有效（token_version 未动），旧密码仍可登录
    still_valid = client.get("/api/v1/borrowing/my", headers=_headers(token))
    assert still_valid.status_code == 200, still_valid.text
    assert _login(client, username, old_password).status_code == 200


def test_same_password_is_rejected(client, admin):
    """新旧密码相同返回 400，账号保持原状"""
    username, old_password = _create_user(client, admin)
    token = _get_token(client, username, old_password)

    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": old_password, "new_password": old_password},
        headers=_headers(token),
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "新密码不能与旧密码相同"

    # 拒绝后口令未变，token 未被吊销
    assert _login(client, username, old_password).status_code == 200
    still_valid = client.get("/api/v1/borrowing/my", headers=_headers(token))
    assert still_valid.status_code == 200, still_valid.text


def test_new_password_below_minimum_is_422(client, admin):
    """新密码低于最小长度返回 422"""
    username, old_password = _create_user(client, admin)
    token = _get_token(client, username, old_password)

    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": old_password, "new_password": "12345"},
        headers=_headers(token),
    )
    assert resp.status_code == 422, resp.text


def test_new_password_over_bcrypt_bytes_is_422(client, admin):
    """超过 72 字节即使字符数在 128 以内也必须拒绝（bcrypt 只看前 72 字节）"""
    username, old_password = _create_user(client, admin)
    token = _get_token(client, username, old_password)

    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": old_password, "new_password": "a" * 100},
        headers=_headers(token),
    )
    assert resp.status_code == 422, resp.text
    # 文案必须与 admin 重置密码共用同一份（_validate_password），不允许漂移
    assert "密码过长" in resp.text


def test_requires_login(client):
    """未登录改密返回 401"""
    resp = client.post(
        "/api/v1/auth/password",
        json={"old_password": "x", "new_password": "newpass456"},
    )
    assert resp.status_code == 401, resp.text


def test_success_and_failure_are_audited(client, admin, caplog):
    """改密走审计：成功记 ok，失败记 failure，且不落口令内容"""
    username, old_password = _create_user(client, admin)
    token = _get_token(client, username, old_password)

    caplog.set_level(logging.INFO, logger="app.audit")
    client.post(
        "/api/v1/auth/password",
        json={"old_password": "wrong-pass", "new_password": "newpass456"},
        headers=_headers(token),
    )
    client.post(
        "/api/v1/auth/password",
        json={"old_password": old_password, "new_password": "newpass456"},
        headers=_headers(token),
    )

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "action=user_password_change" in m and "result=failure" in m for m in messages
    ), messages
    assert any(
        "action=user_password_change" in m and "result=ok" in m for m in messages
    ), messages
    # 口令明文不得进入审计日志
    assert all("newpass456" not in m for m in messages), messages

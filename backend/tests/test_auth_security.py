"""
登录防护与 JWT 密钥校验的回归测试
"""

from __future__ import annotations

import pytest

from app.config import _COMPROMISED_SECRET_KEYS, _validate_secret_key
from app.utils import rate_limit


class TestLoginProtection:
    def test_repeated_wrong_passwords_are_rate_limited(self, client):
        statuses = []
        for _ in range(rate_limit.LOGIN_ACCOUNT_LIMIT[1] + 1):
            response = client.post(
                "/api/v1/auth/login",
                data={"username": "admin", "password": "wrong-password"},
            )
            statuses.append(response.status_code)

        assert statuses[: rate_limit.LOGIN_ACCOUNT_LIMIT[1]] == [401] * rate_limit.LOGIN_ACCOUNT_LIMIT[1]
        assert statuses[-1] == 429
        assert "Retry-After" in response.headers

    def test_successful_logins_do_not_consume_failure_quota(self, client):
        """
        共享出口下的正常登录不能被“IP + 用户名”失败桶拦住
        """
        for _ in range(rate_limit.LOGIN_ACCOUNT_LIMIT[1] + 1):
            response = client.post(
                "/api/v1/auth/login",
                data={"username": "admin", "password": "123456"},
            )
            assert response.status_code == 200
            assert "access_token" in response.json()

    def test_unknown_user_still_runs_password_check(self, client, monkeypatch):
        from app.routers import auth

        calls = []

        def fake_verify(plain, hashed):
            calls.append((plain, hashed))
            return False

        monkeypatch.setattr(auth, "verify_password", fake_verify)
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "definitely-not-a-user", "password": "whatever"},
        )
        assert response.status_code == 401
        assert calls and calls[0][1] == auth._DUMMY_PASSWORD_HASH


class TestOptionalAuth:
    def test_missing_credentials_still_means_guest(self, client):
        response = client.get("/api/v1/regulations/search")
        assert response.status_code == 200

    @pytest.mark.parametrize("header", ["Basic abc", "Token abc", "Bearer not-a-jwt"])
    def test_present_but_invalid_credentials_are_rejected(self, client, header):
        response = client.get("/api/v1/regulations/search", headers={"Authorization": header})
        assert response.status_code == 401


class TestLoginResponse:
    def test_login_response_includes_full_name(self, client):
        """CT-08：前端 displayName 优先 full_name，登录响应必须带回且与库中一致。"""
        import sqlite3

        from app.config import sqlite_file_path

        response = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        assert response.status_code == 200
        user = response.json()["user"]
        assert user["username"] == "admin"

        con = sqlite3.connect(sqlite_file_path())
        try:
            row = con.execute("SELECT full_name FROM users WHERE username = 'admin'").fetchone()
        finally:
            con.close()
        assert row is not None
        # 与库中一致且非空：空值会让前端的 full_name 分支形同虚设
        assert user["full_name"] == row[0]
        assert user["full_name"]


class TestSecretKeyValidation:
    @pytest.mark.parametrize("key", sorted(_COMPROMISED_SECRET_KEYS))
    def test_known_committed_keys_are_rejected(self, key):
        with pytest.raises(RuntimeError, match="committed"):
            _validate_secret_key(key)

    def test_short_key_is_rejected(self):
        with pytest.raises(RuntimeError, match="too short"):
            _validate_secret_key("a" * 31)

    def test_strong_key_is_accepted(self):
        assert _validate_secret_key("a" * 64) == "a" * 64

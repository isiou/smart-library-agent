"""登录防护、可选认证与 JWT 密钥校验"""

from __future__ import annotations

import pytest

from app.config import _COMPROMISED_SECRET_KEYS, _validate_secret_key
from app.utils import rate_limit


class TestLoginProtection:
    """登录失败限流与账号存在性探针防护"""

    def test_repeated_wrong_passwords_are_rate_limited(self, client):
        """连续错误密码超限后返回 429 并带 Retry-After"""
        statuses = []
        for _ in range(rate_limit.LOGIN_ACCOUNT_LIMIT[1] + 1):
            response = client.post(
                "/api/v1/auth/login",
                data={"username": "admin", "password": "wrong-password"},
            )
            statuses.append(response.status_code)

        assert (
            statuses[: rate_limit.LOGIN_ACCOUNT_LIMIT[1]]
            == [401] * rate_limit.LOGIN_ACCOUNT_LIMIT[1]
        )
        assert statuses[-1] == 429
        assert "Retry-After" in response.headers

    def test_successful_logins_do_not_consume_failure_quota(self, client):
        """成功登录不消耗失败配额桶"""
        for _ in range(rate_limit.LOGIN_ACCOUNT_LIMIT[1] + 1):
            response = client.post(
                "/api/v1/auth/login",
                data={"username": "admin", "password": "123456"},
            )
            assert response.status_code == 200
            assert "access_token" in response.json()

    def test_unknown_user_still_runs_password_check(self, client, monkeypatch):
        """不存在的用户也执行一次 dummy 哈希校验"""
        from app.routers import auth

        calls = []

        def fake_verify(plain, hashed):
            """记录校验参数的密码校验桩"""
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
    """可选认证区分无凭据与坏凭据"""

    def test_missing_credentials_still_means_guest(self, client):
        """缺失凭据按游客放行"""
        response = client.get("/api/v1/regulations/search")
        assert response.status_code == 200

    @pytest.mark.parametrize("header", ["Basic abc", "Token abc", "Bearer not-a-jwt"])
    def test_present_but_invalid_credentials_are_rejected(self, client, header):
        """存在但无效的凭据返回 401"""
        response = client.get(
            "/api/v1/regulations/search", headers={"Authorization": header}
        )
        assert response.status_code == 401


class TestLoginResponse:
    """登录响应的用户资料字段"""

    def test_login_response_includes_full_name(self, client):
        """CT-08：前端 displayName 优先 full_name，登录响应必须带回且与库中一致"""
        import sqlite3

        from app.config import sqlite_file_path

        response = client.post(
            "/api/v1/auth/login", data={"username": "admin", "password": "123456"}
        )
        assert response.status_code == 200
        user = response.json()["user"]
        assert user["username"] == "admin"

        con = sqlite3.connect(sqlite_file_path())
        try:
            row = con.execute(
                "SELECT full_name FROM users WHERE username = 'admin'"
            ).fetchone()
        finally:
            con.close()
        assert row is not None
        # 与库中一致且非空：空值会让前端的 full_name 分支形同虚设
        assert user["full_name"] == row[0]
        assert user["full_name"]


class TestSecretKeyValidation:
    """SECRET_KEY 的泄漏与强度校验"""

    @pytest.mark.parametrize("key", sorted(_COMPROMISED_SECRET_KEYS))
    def test_known_committed_keys_are_rejected(self, key):
        """已知泄漏的密钥被拒绝"""
        with pytest.raises(RuntimeError, match="committed"):
            _validate_secret_key(key)

    def test_short_key_is_rejected(self):
        """过短密钥被拒绝"""
        with pytest.raises(RuntimeError, match="too short"):
            _validate_secret_key("a" * 31)

    def test_strong_key_is_accepted(self):
        """足够强度的密钥原样通过"""
        assert _validate_secret_key("a" * 64) == "a" * 64

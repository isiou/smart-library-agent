"""对话限流的测试。

为什么这个功能必须存在：`POST /chat/messages` 对游客开放（有意的产品设计），
而每条消息都会真实调用 DeepSeek 并计费。没有限流时任何匿名调用者都能把额度烧光。
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.utils import rate_limit as rl


@pytest.fixture(autouse=True)
def _clean():
    rl.reset()
    yield
    rl.reset()


class _Req:
    def __init__(self, host: str = "10.0.0.1", forwarded_for: str = ""):
        self.client = type("C", (), {"host": host})()
        self.headers = {"x-forwarded-for": forwarded_for} if forwarded_for else {}


class _User:
    def __init__(self, uid: int = 7):
        self.id = uid


class TestWindowBehaviour:
    def test_guest_passes_until_the_limit_then_429(self):
        req = _Req()
        for _ in range(rl.GUEST_LIMIT[1]):
            rl.check(req, None)
        with pytest.raises(HTTPException) as exc:
            rl.check(req, None)
        assert exc.value.status_code == 429

    def test_429_carries_retry_after(self):
        """客户端要知道等多久，而不是收到一个笼统的错误。"""
        req = _Req()
        for _ in range(rl.GUEST_LIMIT[1]):
            rl.check(req, None)
        with pytest.raises(HTTPException) as exc:
            rl.check(req, None)
        assert "Retry-After" in (exc.value.headers or {})
        assert int(exc.value.headers["Retry-After"]) >= 1

    def test_logged_in_users_get_a_higher_quota(self):
        req = _Req()
        for _ in range(rl.USER_LIMIT[1]):
            rl.check(req, _User())
        with pytest.raises(HTTPException):
            rl.check(req, _User())
        assert rl.USER_LIMIT[1] > rl.GUEST_LIMIT[1]

    def test_account_and_ip_buckets_are_separate(self):
        """同一台机器上，登录用户不应被游客额度牵连。"""
        req = _Req()
        for _ in range(rl.GUEST_LIMIT[1]):
            rl.check(req, None)
        rl.check(req, _User())  # 不应抛出

    def test_different_ips_are_independent(self):
        a, b = _Req("10.0.0.1"), _Req("10.0.0.2")
        for _ in range(rl.GUEST_LIMIT[1]):
            rl.check(a, None)
        with pytest.raises(HTTPException):
            rl.check(a, None)
        rl.check(b, None)  # 另一个 IP 不受影响

    def test_different_accounts_are_independent(self):
        req = _Req()
        for _ in range(rl.USER_LIMIT[1]):
            rl.check(req, _User(1))
        with pytest.raises(HTTPException):
            rl.check(req, _User(1))
        rl.check(req, _User(2))  # 换个账号即可

    def test_window_expiry_frees_the_quota(self, monkeypatch):
        """窗口滑过之后额度必须恢复，否则限流会变成永久封禁。"""
        req = _Req()
        for _ in range(rl.GUEST_LIMIT[1]):
            rl.check(req, None)
        with pytest.raises(HTTPException):
            rl.check(req, None)

        # 把单调时钟往前推一个窗口
        real = rl.time.monotonic
        monkeypatch.setattr(rl.time, "monotonic", lambda: real() + rl.GUEST_LIMIT[0] + 1)
        rl.check(req, None)  # 不应抛出


class TestIdentity:
    def test_guests_are_keyed_by_ip_not_session(self):
        """游客的 session_id 由客户端自带、可随手更换，拿它限流等于没限流。"""
        assert rl.identity_for(_Req("1.2.3.4"), None) == "ip:1.2.3.4"

    def test_users_are_keyed_by_account(self):
        assert rl.identity_for(_Req("1.2.3.4"), _User(42)) == "user:42"

    def test_missing_client_does_not_crash(self):
        req = type("R", (), {"client": None})()
        assert rl.identity_for(req, None) == "ip:unknown"

    def test_forwarded_header_is_ignored_from_untrusted_peer(self, monkeypatch):
        monkeypatch.setattr(
            "app.config.TRUSTED_PROXY_NETWORKS",
            (rl.ipaddress.ip_network("10.0.0.0/8"),),
        )
        assert rl.identity_for(_Req("192.0.2.8", "1.2.3.4"), None) == "ip:192.0.2.8"

    def test_trusted_proxy_uses_first_untrusted_forwarded_ip(self, monkeypatch):
        monkeypatch.setattr(
            "app.config.TRUSTED_PROXY_NETWORKS",
            (
                rl.ipaddress.ip_network("10.0.0.0/8"),
                rl.ipaddress.ip_network("192.168.0.0/16"),
            ),
        )
        request = _Req("10.0.0.4", "198.51.100.8, 192.168.1.9")
        assert rl.identity_for(request, None) == "ip:198.51.100.8"

    def test_malformed_forwarded_chain_falls_back_to_peer(self, monkeypatch):
        monkeypatch.setattr(
            "app.config.TRUSTED_PROXY_NETWORKS",
            (rl.ipaddress.ip_network("10.0.0.0/8"),),
        )
        assert rl.identity_for(_Req("10.0.0.4", "not-an-ip"), None) == "ip:10.0.0.4"


class TestUsageReporting:
    def test_usage_tracks_remaining(self):
        req = _Req()
        for _ in range(3):
            rl.check(req, None)
        usage = rl.current_usage(req, None)
        assert usage["used"] == 3
        assert usage["remaining"] == rl.GUEST_LIMIT[1] - 3
        assert usage["limit"] == rl.GUEST_LIMIT[1]


class TestSweep:
    def test_sweep_drops_expired_buckets(self, monkeypatch):
        """长期运行的进程不能因为键无限增长而泄漏内存。"""
        req = _Req()
        rl.check(req, None)
        assert rl._hits

        real = rl.time.monotonic
        monkeypatch.setattr(rl.time, "monotonic", lambda: real() + rl.GUEST_LIMIT[0] + 1)
        rl._last_sweep = 0.0  # 允许立即清理
        rl.check(req, None)
        # 旧的空桶已被清掉，只剩刚写入的那一条
        assert len(rl._hits["ip:10.0.0.1"]) == 1


class TestChatEndpoint:
    def test_endpoint_is_wired_to_the_limiter(self, client):
        """限流必须真的挂在端点上 —— 单元测试通过但没接线是最容易犯的错。"""
        import inspect

        from app.routers import chat

        source = inspect.getsource(chat.send_message)
        assert "rate_limit.check(" in source

    def test_guest_can_still_chat_within_quota(self, client):
        """限额之内不能误伤正常使用。这里只验证请求没被 429 拦下 ——
        真正的 LLM 调用在本套件里是离线的，会以其他方式失败。"""
        resp = client.post(
            "/api/v1/chat/messages",
            # 字段名必须是 `content`（`schemas/chat.py::MessageRequest`）。
            # 回归绊线：写成 `message` 时请求必然 422，而 `assert != 429` 恒真 ——
            # 一条无论限流器是否接线都会通过的断言。下面的 `!= 422` 守住这条：
            # 只断言「没被限流」而不确认「请求真的通过了校验」，等于什么都没测。
            json={
                "session_id": "guest-ratelimit-test",
                "content": "你好",
                "keep_context": False,
            },
        )
        assert resp.status_code != 422, "request must pass validation for this assertion to mean anything"
        assert resp.status_code != 429

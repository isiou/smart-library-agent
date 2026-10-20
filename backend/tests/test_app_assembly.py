"""应用装配层的策略推导。

`CORS_ORIGINS=*` 与 `allow_credentials=True` 同时成立时，浏览器会拒绝这个响应，
而失败只在控制台里可见 —— 这一条把「通配来源就关掉凭据」变成可断言的行为。
本项目的认证走 Authorization 头的 Bearer 令牌，关掉凭据不影响任何现有功能。
"""

from __future__ import annotations

from app.main import _cors_policy


def test_explicit_origins_keep_credentials():
    policy = _cors_policy("http://localhost:5173, http://127.0.0.1:5173")

    assert policy["allow_origins"] == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert policy["allow_credentials"] is True


def test_wildcard_origin_disables_credentials():
    policy = _cors_policy("http://localhost:5173,*")

    assert "*" in policy["allow_origins"]
    assert policy["allow_credentials"] is False


def test_empty_origin_list_allows_no_cross_origin():
    policy = _cors_policy("  , ,")

    assert policy["allow_origins"] == []
    assert policy["allow_credentials"] is True

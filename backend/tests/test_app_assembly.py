"""应用装配层的 CORS 策略推导：通配来源与凭据不能同时开启。"""

from __future__ import annotations

from app.main import _cors_policy


def test_explicit_origins_keep_credentials():
    """显式来源列表保留凭据许可。"""
    policy = _cors_policy("http://localhost:5173, http://127.0.0.1:5173")

    assert policy["allow_origins"] == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert policy["allow_credentials"] is True


def test_wildcard_origin_disables_credentials():
    """含通配来源时关闭凭据许可。"""
    policy = _cors_policy("http://localhost:5173,*")

    assert "*" in policy["allow_origins"]
    assert policy["allow_credentials"] is False


def test_empty_origin_list_allows_no_cross_origin():
    """空白来源列表不允许任何跨域。"""
    policy = _cors_policy("  , ,")

    assert policy["allow_origins"] == []
    assert policy["allow_credentials"] is True

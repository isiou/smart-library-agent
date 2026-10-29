"""
应用装配层的策略推导，通配来源与凭据不能同时开启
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

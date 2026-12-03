"""AI 解读端点限流，且与对话、管理端分别分桶"""

# AI 解读真实计费，端点必须限流，防止生成按钮被脚本刷用

from __future__ import annotations

import types

import pytest

from app.services import analysis_service as svc
from app.services import reader_profile_service as rps
from app.utils import rate_limit


@pytest.fixture(autouse=True)
def _reset_buckets():
    """用例前后重置进程内限流桶"""
    rate_limit.reset()
    yield
    rate_limit.reset()


class _Req:
    """限流测试用的 Request 替身，只暴露 `client` 与 `headers`"""

    def __init__(self):
        self.client = types.SimpleNamespace(host="203.0.113.9")
        self.headers: dict[str, str] = {}


class _User:
    """限流测试用的最小用户替身"""

    id = 7
    role = "student"


def _facts():
    """返回最小的读者事实载荷"""
    return {
        "borrowing": {"total": 12},
        "scope_note": "只含借阅数据",
        "sufficient": True,
    }


async def _stub_result(*args, **kwargs):
    """返回固定解读结果的桩"""

    class _R:
        """提供 to_dict 的解读结果替身"""

        def to_dict(self):
            """返回固定的解读载荷"""
            return {
                "scope": "reader",
                "subject_key": "1",
                "title": "画像",
                "summary": "摘要",
                "findings": [],
                "actions": [],
                "cited_numbers": [],
                "provider": "deepseek",
                "cached": False,
                "generated_at": "2026-10-19T00:00:00+00:00",
            }

    return _R()


def test_analysis_bucket_is_independent_from_chat():
    """对话额度用尽后解读额度仍可用"""
    req = _Req()

    for _ in range(rate_limit.USER_LIMIT[1]):
        rate_limit.check(req, _User())

    # 对话额度用尽之后，生成额度必须还在
    rate_limit.check(req, _User(), limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")


def test_analysis_endpoint_is_rate_limited(client, student, monkeypatch):
    """解读端点超配额返回 429 并带 Retry-After"""

    async def fake_facts(session, user):
        """返回固定读者事实的桩"""
        return _facts()

    monkeypatch.setattr(rps, "build_reader_facts", fake_facts)
    monkeypatch.setattr(svc, "analyze", _stub_result)

    url = "/api/v1/analysis/reader"
    for index in range(rate_limit.ANALYSIS_LIMIT[1]):
        resp = client.post(url, headers=student)
        assert (
            resp.status_code == 200
        ), f"第 {index + 1} 次就失败了：{resp.status_code} {resp.text}"

    resp = client.post(url, headers=student)
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


def test_admin_ai_bucket_is_independent_and_enforced():
    """管理端配额桶独立，超限时返回 429"""
    req = _Req()

    for _ in range(rate_limit.ADMIN_AI_LIMIT[1]):
        rate_limit.check(
            req, _User(), limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai"
        )

    # 管理端额度用尽后，分析与对话额度仍然可用
    rate_limit.check(req, _User(), limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")
    rate_limit.check(req, _User())

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        rate_limit.check(
            req, _User(), limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai"
        )
    assert excinfo.value.status_code == 429

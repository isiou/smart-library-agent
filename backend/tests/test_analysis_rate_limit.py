"""AI 解读端点也要限流，而且必须与对话分桶。

`POST /analysis/reader` 与 `POST /analysis/space` 每次都可能真的调用模型并按成功请求
计费。此前只有 `/chat/messages` 有限流，于是任何登录账号都能把生成按钮当成脚本目标：
一次 3–10 秒、一次一发地烧额度，而限流器对此一无所知。

分桶的理由不是洁癖：共用一个桶会让「聊得多的人点不动生成按钮」这种耦合凭空出现。
"""

from __future__ import annotations

import types

import pytest

from app.services import analysis_service as svc
from app.services import reader_profile_service as rps
from app.utils import rate_limit


@pytest.fixture(autouse=True)
def _reset_buckets():
    rate_limit.reset()
    yield
    rate_limit.reset()


class _Req:
    """够用的 Request 替身：限流只读 `client` 与 `headers`。"""

    def __init__(self):
        self.client = types.SimpleNamespace(host="203.0.113.9")
        self.headers: dict[str, str] = {}


class _User:
    id = 7
    role = "student"


def _facts():
    return {
        "borrowing": {"total": 12},
        "scope_note": "只含借阅数据",
        "sufficient": True,
    }


async def _stub_result(*args, **kwargs):
    class _R:
        def to_dict(self):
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
    req = _Req()

    for _ in range(rate_limit.USER_LIMIT[1]):
        rate_limit.check(req, _User())

    # 对话额度用尽之后，生成额度必须还在
    rate_limit.check(req, _User(), limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")


def test_analysis_endpoint_is_rate_limited(client, student, monkeypatch):
    async def fake_facts(session, user):
        return _facts()

    monkeypatch.setattr(rps, "build_reader_facts", fake_facts)
    monkeypatch.setattr(svc, "analyze", _stub_result)

    url = "/api/v1/analysis/reader"
    for index in range(rate_limit.ANALYSIS_LIMIT[1]):
        resp = client.post(url, headers=student)
        assert resp.status_code == 200, f"第 {index + 1} 次就失败了：{resp.status_code} {resp.text}"

    resp = client.post(url, headers=student)
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


def test_admin_ai_bucket_is_independent_and_enforced():
    """管理端付费操作有独立配额桶，且与对话/分析互不挤占。"""
    req = _Req()

    for _ in range(rate_limit.ADMIN_AI_LIMIT[1]):
        rate_limit.check(req, _User(), limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")

    # 管理端额度用尽后，分析与对话额度仍然可用
    rate_limit.check(req, _User(), limit=rate_limit.ANALYSIS_LIMIT, scope="analysis")
    rate_limit.check(req, _User())

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        rate_limit.check(req, _User(), limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    assert excinfo.value.status_code == 429

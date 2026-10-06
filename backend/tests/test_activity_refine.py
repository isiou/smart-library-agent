"""AI 整理层的测试。

**不调用真实 LLM**：`DocumentService.refine_activity` 在需要时被替换为桩函数。

覆盖三件最容易出错的事：
1. **依据回填校验** —— AI 编一个日期并顺手编一句依据，必须被抓住；
2. **字段真的写回** —— 早先 `location` / `organizer` 通过了校验却没写库（真实缺陷）；
3. **原文永不丢失** —— AI 改写会出错，`content_raw` 是唯一的复核依据。
"""

from __future__ import annotations

import pytest

from app.services import activity_service as svc
from app.services.document_service import _parse_activity_response


RAW_ARTICLE = """【讲座预告】人工智能的前沿进展

时间：2025年3月15日（周六）19:00
地点：图书馆三楼
报告厅
主办单位：计算机学院

点击上方蓝字关注我们，获取更多讲座信息！
"""

GOOD_REPLY = {
    "content": "【讲座预告】人工智能的前沿进展\n\n时间：2025年3月15日 19:00\n"
    "地点：图书馆三楼报告厅\n主办单位：计算机学院",
    "summary": "计算机学院主办的人工智能前沿讲座",
    "kind": "讲座",
    "start_at": "2025-03-15 19:00",
    "start_at_evidence": "2025年3月15日（周六）19:00",
    "location": "图书馆三楼报告厅",
    "location_evidence": "地点：图书馆三楼报告厅",
    "organizer": "计算机学院",
    "organizer_evidence": "主办单位：计算机学院",
    "confidence": {"start_at": "high", "location": "high", "organizer": "high"},
    "notes": "未提及结束时间",
}


# ============================================================
# 依据回填校验
# ============================================================


class TestEvidenceVerification:
    def test_real_evidence_passes_even_across_hard_line_breaks(self):
        """公众号正文常把一句硬折成多行，而 AI 引用依据时会写成连续一行。"""
        parsed = {
            "location": "图书馆三楼报告厅",
            "location_evidence": "地点：图书馆三楼报告厅",  # 原文里中间有个换行
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["location"] is True

    def test_fabricated_evidence_is_caught(self):
        parsed = {
            "start_at": "2025-03-15 19:00",
            "start_at_evidence": "活动将于3月15日晚七点开始",  # 原文没有这句
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["start_at"] is False

    def test_value_without_evidence_is_unverified(self):
        """「没给依据」和「依据是假的」对学生是同一件事 —— 都不该直接展示。"""
        parsed = {"start_at": "2025-03-15 19:00", "start_at_evidence": ""}
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["start_at"] is False

    def test_empty_field_needs_no_evidence(self):
        """字段本来就没抽到，无所谓验不验证。"""
        assert svc.verify_evidence({"end_at": "", "end_at_evidence": ""}, RAW_ARTICLE)["end_at"] is True

    def test_wrong_organizer_is_caught(self):
        """AI 把主办方写成了另一家 —— 依据在原文里找不到。"""
        parsed = {
            "organizer": "历史学院",
            "organizer_evidence": "主办单位：历史学院",
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["organizer"] is False


# ============================================================
# 解析模型输出
# ============================================================


class TestResponseParsing:
    @pytest.mark.parametrize(
        "raw",
        [
            '{"content":"x"}',
            "```json\n" + '{"content":"x"}' + "\n```",
            '前言 {"content":"x"} 后语',
        ],
    )
    def test_tolerates_wrappers(self, raw):
        assert _parse_activity_response(raw) == {"content": "x"}

    @pytest.mark.parametrize("raw", ["", "不是 JSON", "[]", '{"content":'])
    def test_rejects_junk(self, raw):
        """返回 None（而不是 {}），让调用方能区分「答坏了」与「字段是空的」。"""
        assert _parse_activity_response(raw) is None


# ============================================================
# 写回
# ============================================================


class _FakeActivity:
    """Minimal stand-in so apply_refinement can be tested without a DB."""

    def __init__(self, **kw):
        self.id = 1
        self.title = "测试活动"
        self.summary = None
        self.content = RAW_ARTICLE
        self.content_raw = None
        self.start_at = None
        self.end_at = None
        self.location = None
        self.organizer = None
        self.kind = "其他"
        self.status = "published"
        self.refine_status = "pending"
        self.refined_at = None
        self.refine_provider = ""
        self.refine_notes = None
        self.field_evidence = None
        self.field_verified = None
        self.field_confidence = None
        for k, v in kw.items():
            setattr(self, k, v)


class TestApplyRefinement:
    def test_writes_back_every_extracted_field(self):
        """**真实回归**：`location` / `organizer` 曾经通过了依据校验却从未写库 ——
        而这两个字段正是 AI 抽取的主要目标。
        """
        activity = _FakeActivity()
        svc.apply_refinement(activity, GOOD_REPLY, provider="test")

        assert activity.location == "图书馆三楼报告厅"
        assert activity.organizer == "计算机学院"
        assert activity.kind == "讲座"
        assert activity.summary
        assert activity.start_at is not None
        assert activity.start_at.strftime("%Y-%m-%d %H:%M") == "2025-03-15 19:00"
        assert "图书馆三楼报告厅" in activity.content

    def test_saves_the_raw_text_once(self):
        """原文只存一次，后续整理不再覆盖它。"""
        activity = _FakeActivity()
        svc.apply_refinement(activity, GOOD_REPLY)
        assert activity.content_raw == RAW_ARTICLE

        # 第二次整理：content_raw 保持不变，即使 content 已经变了
        svc.apply_refinement(activity, {**GOOD_REPLY, "content": "完全不同的正文"})
        assert activity.content_raw == RAW_ARTICLE
        assert activity.content == "完全不同的正文"

    def test_unverified_fields_demote_to_draft(self):
        """追溯不到出处的字段不能未经核对就展示给学生。"""
        activity = _FakeActivity(status="published")
        bad = {
            **GOOD_REPLY,
            "start_at": "2025-04-01 09:00",
            "start_at_evidence": "活动定于4月1日上午九点开始",
        }
        result = svc.apply_refinement(activity, bad)
        assert activity.status == "draft"
        assert "start_at" in result["unverified"]

    def test_verified_fields_do_not_demote(self):
        activity = _FakeActivity(status="published")
        svc.apply_refinement(activity, GOOD_REPLY)
        assert activity.status == "published"

    def test_unverified_value_is_kept_not_cleared(self):
        """不清空 —— 清掉会丢掉可能正确的信息；降级交给人工判断就够了。"""
        activity = _FakeActivity()
        bad = {**GOOD_REPLY, "location": "某处", "location_evidence": "原文没有这句"}
        svc.apply_refinement(activity, bad)
        assert activity.location == "某处"
        assert activity.field_verified["location"] is False

    def test_invalid_kind_is_corrected(self):
        """模型偶尔自创一个 kind，必须落回合法取值。"""
        activity = _FakeActivity()
        svc.apply_refinement(activity, {**GOOD_REPLY, "kind": "野餐"})
        assert activity.kind in svc.KINDS

    def test_records_provider_and_evidence(self):
        activity = _FakeActivity()
        svc.apply_refinement(activity, GOOD_REPLY, provider="deepseek")
        assert activity.refine_provider == "deepseek"
        assert activity.refine_status == "done"
        assert activity.refined_at is not None
        assert activity.field_evidence["location"] == "地点：图书馆三楼报告厅"
        assert activity.field_confidence["start_at"] == "high"


class TestDatetimeParsing:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2025-03-15 19:00", "2025-03-15 19:00"),
            ("2025-03-15T19:00:00", "2025-03-15 19:00"),
            ("2025-03-15", "2025-03-15 00:00"),
            ("2025/03/15 19:00", "2025-03-15 19:00"),
        ],
    )
    def test_accepts_common_formats(self, raw, expected):
        got = svc._parse_ai_datetime(raw)
        assert got is not None
        assert got.strftime("%Y-%m-%d %H:%M") == expected

    @pytest.mark.parametrize("raw", ["", "下周三", "待定", None, "2025年3月15日"])
    def test_rejects_anything_else(self, raw):
        """宁可留空也不要猜 —— 一个猜出来的日期会以「确定」的样子展示。"""
        assert svc._parse_ai_datetime(raw) is None


# ============================================================
# API 权限与端点
# ============================================================


class TestRefineApi:
    def _headers(self, client, user: str) -> dict:
        resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_guest_cannot_refine(self, client):
        assert client.post("/api/v1/activities/1/refine").status_code == 401
        assert client.post("/api/v1/activities/refine-batch", json={}).status_code == 401

    def test_student_cannot_refine(self, client):
        """整理会真实计费，学生不能触发。"""
        headers = self._headers(client, "student1")
        assert client.post("/api/v1/activities/1/refine", headers=headers).status_code == 403
        assert client.post("/api/v1/activities/refine-batch", json={}, headers=headers).status_code == 403

    def test_refining_a_missing_activity_is_404(self, client):
        headers = self._headers(client, "admin")
        assert client.post("/api/v1/activities/99999999/refine", headers=headers).status_code == 404

    def test_refinement_is_a_post_not_a_get(self, client):
        """整理要调 LLM，必须是显式 POST —— 不能随页面加载自动触发。"""
        from app.main import app

        methods: dict[str, set[str]] = {}
        for route in app.routes:
            path = getattr(route, "path", "")
            if "refine" in path:
                methods.setdefault(path, set()).update(getattr(route, "methods", []) or [])
        assert methods, "没有找到 refine 端点"
        for path, verbs in methods.items():
            assert "GET" not in verbs, f"{path} 不应支持 GET"


# ============================================================
# 端到端（打桩 LLM）
# ============================================================


class TestRefinePipeline:
    def _headers(self, client, user: str) -> dict:
        resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def _make(self, client, headers, **kw) -> dict:
        payload = {
            "title": "整理测试活动",
            "status": "published",
            "kind": "其他",
            "content": RAW_ARTICLE,
        }
        payload.update(kw)
        resp = client.post("/api/v1/activities", json=payload, headers=headers)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def test_end_to_end_with_a_stubbed_model(self, client, monkeypatch):
        from app.services import document_service

        monkeypatch.setattr(
            document_service.DocumentService,
            "refine_activity",
            staticmethod(lambda raw, provider="": GOOD_REPLY),
        )

        headers = self._headers(client, "admin")
        created = self._make(client, headers)
        try:
            resp = client.post(f"/api/v1/activities/{created['id']}/refine", headers=headers)
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "done"

            detail = client.get(f"/api/v1/activities/{created['id']}", headers=headers).json()
            assert detail["refine_status"] == "done"
            assert detail["location"] == "图书馆三楼报告厅"
            assert detail["organizer"] == "计算机学院"
            assert detail["start_at"].startswith("2025-03-15")
            assert all(detail["field_verified"].values())
            assert detail["status"] == "published"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)

    def test_fabricated_evidence_demotes_and_hides_from_students(self, client, monkeypatch):
        from app.services import document_service

        bad = {
            **GOOD_REPLY,
            "start_at": "2025-04-01 09:00",
            "start_at_evidence": "活动定于4月1日上午九点开始",
        }
        monkeypatch.setattr(
            document_service.DocumentService,
            "refine_activity",
            staticmethod(lambda raw, provider="": bad),
        )

        admin = self._headers(client, "admin")
        student = self._headers(client, "student1")
        created = self._make(client, admin, title="编造依据测试活动XYZ")
        try:
            resp = client.post(f"/api/v1/activities/{created['id']}/refine", headers=admin)
            assert "start_at" in resp.json()["unverified_fields"]

            detail = client.get(f"/api/v1/activities/{created['id']}", headers=admin).json()
            assert detail["status"] == "draft"
            assert detail["start_at"] is not None, "字段应保留，交管理员判断"

            visible = [
                i["title"] for i in client.get("/api/v1/activities?size=100", headers=student).json()["items"]
            ]
            assert created["title"] not in visible
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=admin)

    def test_unparseable_output_keeps_the_raw_text(self, client, monkeypatch):
        from app.services import document_service

        monkeypatch.setattr(
            document_service.DocumentService,
            "refine_activity",
            staticmethod(lambda raw, provider="": {"content": raw, "parse_failed": True}),
        )

        headers = self._headers(client, "admin")
        created = self._make(client, headers, title="解析失败测试活动")
        try:
            resp = client.post(f"/api/v1/activities/{created['id']}/refine", headers=headers)
            assert resp.json()["status"] == "failed"
            detail = client.get(f"/api/v1/activities/{created['id']}", headers=headers).json()
            assert detail["refine_status"] == "failed"
            assert detail["content"], "正文不能因为整理失败而丢失"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)

    def test_activity_without_content_is_skipped(self, client, monkeypatch):
        from app.services import document_service

        called = {"n": 0}

        def _spy(raw, provider=""):
            called["n"] += 1
            return GOOD_REPLY

        monkeypatch.setattr(document_service.DocumentService, "refine_activity", staticmethod(_spy))

        headers = self._headers(client, "admin")
        created = self._make(client, headers, title="空正文测试活动", content="")
        try:
            resp = client.post(f"/api/v1/activities/{created['id']}/refine", headers=headers)
            assert resp.json()["status"] == "skipped"
            assert called["n"] == 0, "空正文不该浪费一次 LLM 调用"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)


@pytest.mark.asyncio
async def test_scheduled_refinement_targets_only_imported_ids(monkeypatch):
    from app import main

    scheduled = []
    called = []

    async def fake_refine_many(session_factory, activity_ids, *, provider=""):
        called.extend(activity_ids)
        return {"done": len(activity_ids), "failed": 0, "unverified_fields": []}

    monkeypatch.setattr(svc, "refine_many", fake_refine_many)
    monkeypatch.setattr(main, "track_background_task", scheduled.append)

    result = await svc.schedule_refinement([31, 47], provider="ollama")
    await scheduled[0]

    assert result == {"scheduled": 2}
    assert called == [31, 47]

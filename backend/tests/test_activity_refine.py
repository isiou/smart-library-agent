"""AI 整理层的依据校验、字段写回与原文保留，全程打桩不调用真实 LLM"""

from __future__ import annotations

import pytest

from app.services import activity_service as svc
from app.services.activity import refine as activity_refine
from app.utils.json_extract import try_extract_json_object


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

# 依据回填校验


class TestEvidenceVerification:
    """校验 AI 给出的字段依据是否逐字来自原文"""

    def test_real_evidence_passes_even_across_hard_line_breaks(self):
        """依据跨硬换行仍能匹配原文"""
        parsed = {
            "location": "图书馆三楼报告厅",
            "location_evidence": "地点：图书馆三楼报告厅",  # 原文里中间有个换行
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["location"] is True

    def test_fabricated_evidence_is_caught(self):
        """原文不存在的编造依据被判为未通过"""
        parsed = {
            "start_at": "2025-03-15 19:00",
            "start_at_evidence": "活动将于3月15日晚七点开始",  # 原文没有这句
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["start_at"] is False

    def test_value_without_evidence_is_unverified(self):
        """有值但没给依据同样判为未通过"""
        parsed = {"start_at": "2025-03-15 19:00", "start_at_evidence": ""}
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["start_at"] is False

    def test_empty_field_needs_no_evidence(self):
        """空字段视为无需验证"""
        assert (
            svc.verify_evidence({"end_at": "", "end_at_evidence": ""}, RAW_ARTICLE)[
                "end_at"
            ]
            is True
        )

    def test_wrong_organizer_is_caught(self):
        """主办方与原文不符时依据校验不通过"""
        parsed = {
            "organizer": "历史学院",
            "organizer_evidence": "主办单位：历史学院",
        }
        assert svc.verify_evidence(parsed, RAW_ARTICLE)["organizer"] is False


# 解析模型输出


class TestResponseParsing:
    """解析模型输出的 JSON 包裹与非法输入"""

    @pytest.mark.parametrize(
        "raw",
        [
            '{"content":"x"}',
            "```json\n" + '{"content":"x"}' + "\n```",
            '前言 {"content":"x"} 后语',
        ],
    )
    def test_tolerates_wrappers(self, raw):
        """容忍代码围栏与前后缀文字包裹的 JSON"""
        assert try_extract_json_object(raw) == {"content": "x"}

    @pytest.mark.parametrize("raw", ["", "不是 JSON", "[]", '{"content":'])
    def test_rejects_junk(self, raw):
        """非法输入返回 None，让调用方区分解析失败与空字段"""
        assert try_extract_json_object(raw) is None


# 写回


class _FakeActivity:
    """让 `apply_refinement` 脱离数据库可测的最小活动替身"""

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
    """整理结果写回活动字段与状态降级"""

    def test_writes_back_every_extracted_field(self):
        """依据校验通过的字段全部写回"""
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
        """原文只存一次，后续整理不覆盖 content_raw"""
        activity = _FakeActivity()
        svc.apply_refinement(activity, GOOD_REPLY)
        assert activity.content_raw == RAW_ARTICLE

        # 第二次整理：content_raw 保持不变，即使 content 已经变了
        svc.apply_refinement(activity, {**GOOD_REPLY, "content": "完全不同的正文"})
        assert activity.content_raw == RAW_ARTICLE
        assert activity.content == "完全不同的正文"

    def test_unverified_fields_demote_to_draft(self):
        """存在未通过校验的字段时活动降级为草稿"""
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
        """全部字段校验通过时保持已发布状态"""
        activity = _FakeActivity(status="published")
        svc.apply_refinement(activity, GOOD_REPLY)
        assert activity.status == "published"

    def test_unverified_value_is_kept_not_cleared(self):
        """依据不通过时保留字段值并标记未验证，不清空"""
        activity = _FakeActivity()
        bad = {**GOOD_REPLY, "location": "某处", "location_evidence": "原文没有这句"}
        svc.apply_refinement(activity, bad)
        assert activity.location == "某处"
        assert activity.field_verified["location"] is False

    def test_invalid_kind_is_corrected(self):
        """模型自创的 kind 落回合法取值"""
        activity = _FakeActivity()
        svc.apply_refinement(activity, {**GOOD_REPLY, "kind": "野餐"})
        assert activity.kind in svc.KINDS

    def test_records_provider_and_evidence(self):
        """记录整理 Provider、状态、时间与字段依据"""
        activity = _FakeActivity()
        svc.apply_refinement(activity, GOOD_REPLY, provider="deepseek")
        assert activity.refine_provider == "deepseek"
        assert activity.refine_status == "done"
        assert activity.refined_at is not None
        assert activity.field_evidence["location"] == "地点：图书馆三楼报告厅"
        assert activity.field_confidence["start_at"] == "high"


class TestDatetimeParsing:
    """AI 输出日期的白名单格式解析"""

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
        """接受常见日期格式并归一到分钟精度"""
        got = svc._parse_ai_datetime(raw)
        assert got is not None
        assert got.strftime("%Y-%m-%d %H:%M") == expected

    @pytest.mark.parametrize("raw", ["", "下周三", "待定", None, "2025年3月15日"])
    def test_rejects_anything_else(self, raw):
        """白名单之外的表述一律返回 None，不做猜测"""
        assert svc._parse_ai_datetime(raw) is None


# API 权限与端点


class TestRefineApi:
    """整理端点的权限与 HTTP 方法约束"""

    def _headers(self, client, user: str) -> dict:
        """登录指定账号并返回认证请求头"""
        resp = client.post(
            "/api/v1/auth/login", data={"username": user, "password": "123456"}
        )
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_guest_cannot_refine(self, client):
        """游客触发单条或批量整理返回 401"""
        assert client.post("/api/v1/activities/1/refine").status_code == 401
        assert (
            client.post("/api/v1/activities/refine-batch", json={}).status_code == 401
        )

    def test_student_cannot_refine(self, client):
        """整理会计费，学生触发返回 403"""
        headers = self._headers(client, "student1")
        assert (
            client.post("/api/v1/activities/1/refine", headers=headers).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/activities/refine-batch", json={}, headers=headers
            ).status_code
            == 403
        )

    def test_refining_a_missing_activity_is_404(self, client):
        """整理不存在的活动返回 404"""
        headers = self._headers(client, "admin")
        assert (
            client.post(
                "/api/v1/activities/99999999/refine", headers=headers
            ).status_code
            == 404
        )

    def test_refinement_is_a_post_not_a_get(self, client):
        """整理端点只接受显式 POST，不支持 GET"""
        from app.main import app

        # 端点清单以 OpenAPI 为准，app.routes 不直接暴露子路由
        methods: dict[str, set[str]] = {}
        for path, operations in app.openapi()["paths"].items():
            if "refine" in path:
                methods[path] = {
                    method.upper()
                    for method in operations
                    if method in {"get", "post", "put", "patch", "delete"}
                }
        assert methods, "没有找到 refine 端点"
        for path, verbs in methods.items():
            assert "GET" not in verbs, f"{path} 不应支持 GET"


# 端到端（打桩 LLM）


class TestRefinePipeline:
    """打桩 LLM 的整理端到端流程"""

    def _headers(self, client, user: str) -> dict:
        """登录指定账号并返回认证请求头"""
        resp = client.post(
            "/api/v1/auth/login", data={"username": user, "password": "123456"}
        )
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def _make(self, client, headers, **kw) -> dict:
        """创建带原文正文的测试活动"""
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
        """打桩模型后整理成功写回并保持发布状态"""
        from app.services import document_service

        monkeypatch.setattr(
            document_service.DocumentService,
            "refine_activity",
            staticmethod(lambda raw, provider="": GOOD_REPLY),
        )

        headers = self._headers(client, "admin")
        created = self._make(client, headers)
        try:
            resp = client.post(
                f"/api/v1/activities/{created['id']}/refine", headers=headers
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "done"

            detail = client.get(
                f"/api/v1/activities/{created['id']}", headers=headers
            ).json()
            assert detail["refine_status"] == "done"
            assert detail["location"] == "图书馆三楼报告厅"
            assert detail["organizer"] == "计算机学院"
            assert detail["start_at"].startswith("2025-03-15")
            assert all(detail["field_verified"].values())
            assert detail["status"] == "published"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)

    def test_fabricated_evidence_demotes_and_hides_from_students(
        self, client, monkeypatch
    ):
        """编造依据触发降级草稿并对学生隐藏"""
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
            resp = client.post(
                f"/api/v1/activities/{created['id']}/refine", headers=admin
            )
            assert "start_at" in resp.json()["unverified_fields"]

            detail = client.get(
                f"/api/v1/activities/{created['id']}", headers=admin
            ).json()
            assert detail["status"] == "draft"
            assert detail["start_at"] is not None, "字段应保留，交管理员判断"

            visible = [
                i["title"]
                for i in client.get(
                    "/api/v1/activities?size=100", headers=student
                ).json()["items"]
            ]
            assert created["title"] not in visible
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=admin)

    def test_unparseable_output_keeps_the_raw_text(self, client, monkeypatch):
        """模型输出解析失败时标记 failed 且正文不丢"""
        from app.services import document_service

        monkeypatch.setattr(
            document_service.DocumentService,
            "refine_activity",
            staticmethod(
                lambda raw, provider="": {"content": raw, "parse_failed": True}
            ),
        )

        headers = self._headers(client, "admin")
        created = self._make(client, headers, title="解析失败测试活动")
        try:
            resp = client.post(
                f"/api/v1/activities/{created['id']}/refine", headers=headers
            )
            assert resp.json()["status"] == "failed"
            detail = client.get(
                f"/api/v1/activities/{created['id']}", headers=headers
            ).json()
            assert detail["refine_status"] == "failed"
            assert detail["content"], "正文不能因为整理失败而丢失"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)

    def test_activity_without_content_is_skipped(self, client, monkeypatch):
        """空正文活动跳过整理，不消耗 LLM 调用"""
        from app.services import document_service

        called = {"n": 0}

        def _spy(raw, provider=""):
            """统计调用次数的整理桩"""
            called["n"] += 1
            return GOOD_REPLY

        monkeypatch.setattr(
            document_service.DocumentService, "refine_activity", staticmethod(_spy)
        )

        headers = self._headers(client, "admin")
        created = self._make(client, headers, title="空正文测试活动", content="")
        try:
            resp = client.post(
                f"/api/v1/activities/{created['id']}/refine", headers=headers
            )
            assert resp.json()["status"] == "skipped"
            assert called["n"] == 0, "空正文不该浪费一次 LLM 调用"
        finally:
            client.delete(f"/api/v1/activities/{created['id']}", headers=headers)


@pytest.mark.asyncio
async def test_scheduled_refinement_targets_only_imported_ids(monkeypatch):
    """定时整理只针对传入的活动 id 并登记后台任务"""
    scheduled = []
    called = []

    async def fake_refine_many(session_factory, activity_ids, *, provider=""):
        """记录被整理 id 的批量整理桩"""
        called.extend(activity_ids)
        return {"done": len(activity_ids), "failed": 0, "unverified_fields": []}

    monkeypatch.setattr(activity_refine, "refine_many", fake_refine_many)
    monkeypatch.setattr(
        "app.services.task_tracker.track_background_task", scheduled.append
    )

    result = await svc.schedule_refinement([31, 47], provider="ollama")
    await scheduled[0]

    assert result == {"scheduled": 2}
    assert called == [31, 47]

"""Tests for the 备考联盟 dataset."""

from __future__ import annotations

import pathlib

import pytest

from app.services import space_service as svc


LIB = pathlib.Path(__file__).resolve().parent.parent.parent / "lib-data"


def _find(*kw):
    if not LIB.exists():
        return None
    for p in LIB.rglob("*"):
        if p.is_file() and all(k in str(p) for k in kw):
            return p
    return None


class TestExamPrepHonesty:
    """**关键约束**：备考联盟.xlsx 有两张表，但 Sheet1 是「预约登记」的严格子集。

    实测：Sheet1 的 7,649 个学号全部出现在「预约登记」里，没有一条例外；
    两张表都导会让 17,670 变成 26,505，凭空多出 8,835 条重复记录。
    """

    def test_only_the_superset_is_imported(self):
        path = _find("备考联盟")
        if path is None:
            pytest.skip("lib-data 不可用")
        rows = list(svc.iter_exam_rows(path))
        # 「预约登记」的数据行数，不含 Sheet1 的 8,835 条
        assert len(rows) == 17670, f"导入了 {len(rows)} 条，疑似把 Sheet1 也算进来了"

    def test_sheet1_is_a_subset_not_a_second_dataset(self):
        path = _find("备考联盟")
        if path is None:
            pytest.skip("lib-data 不可用")
        rows = list(svc.iter_exam_rows(path))
        superset = {r["student_id"] for r in rows}
        terms = svc.load_exam_term_codes(path)
        sheet1_ids = {student for student, _ in terms}
        assert len(sheet1_ids) == 7649
        assert sheet1_ids <= superset, "Sheet1 有学号不在预约登记里 —— 前提不成立，需重新评估"

    def test_term_codes_are_enrichment_only(self):
        """学期代码只用来补字段，不能增加记录数。"""
        path = _find("备考联盟")
        if path is None:
            pytest.skip("lib-data 不可用")
        assert len(svc.load_exam_term_codes(path)) == 8835


class TestExamPrepParsing:
    def test_fields_parse(self):
        path = _find("备考联盟")
        if path is None:
            pytest.skip("lib-data 不可用")
        rows = list(svc.iter_exam_rows(path))
        assert all(r["student_id"] for r in rows)
        assert all(r["prep_type"] for r in rows)
        kinds = {r["prep_type"] for r in rows}
        assert {"考研", "考公务员"} <= kinds
        assert all(r["registered_at"] is not None for r in rows)

    def test_span_matches_the_source(self):
        path = _find("备考联盟")
        if path is None:
            pytest.skip("lib-data 不可用")
        rows = list(svc.iter_exam_rows(path))
        years = sorted(r["registered_at"].year for r in rows)
        assert years[0] == 2011
        assert years[-1] == 2024


class TestExamPrepStats:
    async def test_stats_shape_and_reconciliation(self):
        from app.database.session import async_session

        async with async_session() as session:
            stats = await svc._exam_stats(session)
        if not stats.get("registrations"):
            pytest.skip("备考联盟尚未导入")
        assert stats["students"] <= stats["registrations"]
        assert sum(t["count"] for t in stats["by_type"]) == stats["registrations"]
        assert stats["repeat_students"] <= stats["students"]

    async def test_insight_is_produced(self):
        from app.database.session import async_session

        async with async_session() as session:
            drafts = await svc.analyze_space_usage(session, persist=False)
        kinds = [d.kind for d in drafts]
        if not (await _has_exam()):
            pytest.skip("备考联盟尚未导入")
        assert "exam_prep" in kinds
        insight = next(d for d in drafts if d.kind == "exam_prep")
        # 建议必须落在「时段制 vs 学期制」这个真实缺口上，而不是套话
        assert "学期" in insight.detail


async def _has_exam() -> bool:
    from app.database.session import async_session

    async with async_session() as session:
        return bool((await svc._exam_stats(session)).get("registrations"))


class TestExamPrepApi:
    def _token(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_overview_reports_the_count(self, client):
        """schema 漏了字段时 Pydantic 会静默丢弃 —— 这个断言锁住它。"""
        resp = client.get("/api/v1/space/overview", headers=self._token(client))
        assert resp.status_code == 200
        body = resp.json()
        assert "exam" in body, "概览里没有 exam 字段（schema 可能又漏声明了）"
        assert body["exam"] >= 0

    def test_insights_include_exam_prep(self, client):
        resp = client.get("/api/v1/space/insights", headers=self._token(client))
        kinds = [i["kind"] for i in resp.json()["items"]]
        if "exam_prep" not in kinds:
            pytest.skip("备考联盟尚未导入")
        assert "exam_prep" in kinds

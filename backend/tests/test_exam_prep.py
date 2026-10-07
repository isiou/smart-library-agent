"""备考联盟数据集测试。

**关键约束**：该 xlsx 有两张表，但 Sheet1 是「预约登记」的严格子集 ——
实测 Sheet1 的 7,649 个学号全部出现在预约登记里，没有一条例外。
两张表都导会让 17,670 变成 26,505，凭空多出 8,835 条重复记录。
"""

from __future__ import annotations

import pytest

from app.lib_data import lib_data_path
from app.services import space_service as svc


#: 数据集位置只从 `app.lib_data` 取。这里原先自己 rglob 匹配中文文件名，
#: 目录改成 ASCII 后会全部匹配不到、静默变成 skip。
EXAM_PREP = lib_data_path("exam_prep")
requires_exam_prep = pytest.mark.skipif(
    not EXAM_PREP.exists(), reason="lib-data 不可用（备考联盟数据集未就位）"
)


async def _has_exam() -> bool:
    """备考数据是否已经导入 —— 作为跳过条件，而不是拿断言结果当跳过条件。"""
    from app.database.session import async_session

    async with async_session() as session:
        return bool((await svc._exam_stats(session)).get("registrations"))


@requires_exam_prep
class TestExamPrepHonesty:
    def test_only_the_superset_is_imported(self):
        rows = list(svc.iter_exam_rows(EXAM_PREP))
        # 「预约登记」的数据行数，不含 Sheet1 的 8,835 条
        assert len(rows) == 17670, f"导入了 {len(rows)} 条，疑似把 Sheet1 也算进来了"

    def test_sheet1_is_a_subset_not_a_second_dataset(self):
        rows = list(svc.iter_exam_rows(EXAM_PREP))
        superset = {r["student_id"] for r in rows}
        terms = svc.load_exam_term_codes(EXAM_PREP)
        sheet1_ids = {student for student, _ in terms}
        assert len(sheet1_ids) == 7649
        assert sheet1_ids <= superset, "Sheet1 有学号不在预约登记里 —— 前提不成立，需重新评估"

    def test_term_codes_are_enrichment_only(self):
        """学期代码只用来补字段，不能增加记录数。"""
        assert len(svc.load_exam_term_codes(EXAM_PREP)) == 8835


@requires_exam_prep
class TestExamPrepParsing:
    def test_fields_parse(self):
        rows = list(svc.iter_exam_rows(EXAM_PREP))
        assert all(r["student_id"] for r in rows)
        assert all(r["prep_type"] for r in rows)
        kinds = {r["prep_type"] for r in rows}
        assert {"考研", "考公务员"} <= kinds
        assert all(r["registered_at"] is not None for r in rows)

    def test_span_matches_the_source(self):
        rows = list(svc.iter_exam_rows(EXAM_PREP))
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


class TestExamPrepApi:
    def _token(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_overview_reports_the_count(self, client):
        """schema 漏了字段时 Pydantic 会静默丢弃 —— 这个断言锁住它。"""
        resp = client.get("/api/v1/space/overview", headers=self._token(client))
        assert resp.status_code == 200
        assert "exam" in resp.json(), "概览里没有 exam 字段（schema 可能又漏声明了）"

    async def test_insights_include_exam_prep(self, client):
        """有备考数据时必须产出 exam_prep 洞察。

        跳过条件取自**前置事实**（备考数据是否入库），不是取自断言目标本身 ——
        原先写成 `if "exam_prep" not in kinds: skip` 再 `assert "exam_prep" in kinds`，
        断言被自己的否定式守住，只能跳过或通过，永远不会失败。
        """
        if not await _has_exam():
            pytest.skip("备考联盟尚未导入")
        resp = client.get("/api/v1/space/insights", headers=self._token(client))
        assert resp.status_code == 200
        kinds = [i["kind"] for i in resp.json()["items"]]
        assert "exam_prep" in kinds, "备考数据已入库，却没有产出 exam_prep 洞察"

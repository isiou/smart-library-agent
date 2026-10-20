"""备考联盟数据集测试。

关键约束：该 xlsx 有两张表，但 Sheet1 是「预约登记」的严格子集 ——
实测 Sheet1 的 7,649 个学号全部出现在预约登记里，没有一条例外。
两张表都导会让 17,670 变成 26,505，凭空多出 8,835 条重复记录。

`TestExamStatsDelta` 不依赖 lib-data：它往库里插一小份已知构成的探针数据，
断言聚合的增量。

回归绊线：这里不接受 `students <= registrations` 一类的断言 —— 那种不等式由数据
结构本身保证，聚合写错也照样通过。
"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.lib_data import lib_data_path
from app.services import space_service as svc


#: 数据集位置只从 `app.lib_data` 取。回归绊线：这里自己 rglob 匹配中文文件名时，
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

        跳过条件取自前置事实（备考数据是否入库），不是取自断言目标本身。
        回归绊线：`if "exam_prep" not in kinds: skip` 后面再 `assert "exam_prep" in kinds`，
        断言被自己的否定式守住，只能跳过或通过、永远不会失败，等于没有守卫。
        """
        if not await _has_exam():
            pytest.skip("备考联盟尚未导入")
        resp = client.get("/api/v1/space/insights", headers=self._token(client))
        assert resp.status_code == 200
        kinds = [i["kind"] for i in resp.json()["items"]]
        assert "exam_prep" in kinds, "备考数据已入库，却没有产出 exam_prep 洞察"


class TestExamStatsDelta:
    """聚合逻辑本身用已知构成的探针数据来验，不依赖开放数据是否就位。

    探针学号用不可能与匿名化真实数据相撞的字符串；插进去、算一次、按主键删掉。
    断言的是增量，所以测试库里原有若干行也不影响结论。
    """

    PROBE_A = "zz-probe-exam-A"
    PROBE_B = "zz-probe-exam-B"

    async def test_counts_dedupe_and_repeat_definition(self):
        from sqlalchemy import delete, insert

        from app.database.models import ExamPrepRegistration
        from app.database.session import async_session

        probe_rows = [
            # A 登记两次（考研 + 考公务员）→ 计入 repeat_students
            {
                "student_id": self.PROBE_A,
                "prep_type": "考研",
                "registered_at": datetime(2024, 3, 1),
            },
            {
                "student_id": self.PROBE_A,
                "prep_type": "考公务员",
                "registered_at": datetime(2024, 9, 1),
            },
            # B 登记一次 → 只进 registrations 与 students
            {
                "student_id": self.PROBE_B,
                "prep_type": "考研",
                "registered_at": datetime(2024, 4, 1),
            },
        ]

        async with async_session() as session:
            before = await svc._exam_stats(session)
        try:
            async with async_session() as session:
                await session.execute(insert(ExamPrepRegistration), probe_rows)
                await session.commit()
            async with async_session() as session:
                after = await svc._exam_stats(session)
        finally:
            async with async_session() as session:
                await session.execute(
                    delete(ExamPrepRegistration).where(
                        ExamPrepRegistration.student_id.in_([self.PROBE_A, self.PROBE_B])
                    )
                )
                await session.commit()

        # 表原本为空时 `_exam_stats` 只返回 {"registrations": 0}（短路），
        # 所以基线一律按 0 取。
        def value(stats, key):
            return stats.get(key, 0)

        assert value(after, "registrations") - value(before, "registrations") == 3
        assert value(after, "students") - value(before, "students") == 2
        assert value(after, "repeat_students") - value(before, "repeat_students") == 1

        def type_counts(stats):
            return {row["type"]: row["count"] for row in stats.get("by_type", [])}

        assert type_counts(after).get("考研", 0) - type_counts(before).get("考研", 0) == 2
        assert type_counts(after).get("考公务员", 0) - type_counts(before).get("考公务员", 0) == 1


class TestExamStatsEmpty:
    async def test_zero_rows_short_circuits(self):
        """库里没有备考数据时返回 `{"registrations": 0}`，后续字段不该被假装有。"""
        from sqlalchemy import delete, func, select

        from app.database.models import ExamPrepRegistration
        from app.database.session import async_session

        async with async_session() as session:
            remaining = (await session.execute(select(func.count(ExamPrepRegistration.id)))).scalar_one()
            if remaining:
                pytest.skip("测试库里已有备考数据，无法验证空表短路")
            await session.execute(delete(ExamPrepRegistration))
            stats = await svc._exam_stats(session)

        assert stats == {"registrations": 0}

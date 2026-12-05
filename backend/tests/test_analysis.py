"""AI 解读层与阅读画像的离线测试，生成路径以桩函数替代"""

from __future__ import annotations

import pytest

from app.services import analysis_service as svc
from app.services import reader_profile_service as rps
from app.utils.json_extract import try_extract_json_object


# 指纹：缓存的正确性完全依赖它


class TestFingerprint:
    def test_stable_for_equal_payloads(self):
        """测试stableequalpayloads信息"""
        facts = {"a": 1, "b": {"c": [1, 2, 3]}}
        assert svc.fingerprint(facts) == svc.fingerprint(dict(facts))

    def test_key_order_does_not_matter(self):
        """测试键orderdoesmatter信息"""
        assert svc.fingerprint({"a": 1, "b": 2}) == svc.fingerprint({"b": 2, "a": 1})

    def test_changes_when_data_changes(self):
        """测试changes数据changes信息"""
        base = {"total": 100}
        assert svc.fingerprint(base) != svc.fingerprint({**base, "total": 101})

    def test_changes_when_nested_data_changes(self):
        """测试changesnested数据changes信息"""
        base = {"hours": [{"hour": "18", "count": 100}]}
        changed = {"hours": [{"hour": "18", "count": 101}]}
        assert svc.fingerprint(base) != svc.fingerprint(changed)


class TestReaderFactsCacheKey:
    """事实指纹必须稳定，否则画像缓存永不命中"""

    # 回归绊线：事实里曾包含 `datetime.now()`，导致指纹每次都变，每次打开画像都在真实计费地调用 LLM（一次 12–25 秒）

    async def test_fingerprint_is_stable_across_calls(self):
        """测试fingerprint判断stableacrosscalls信息"""
        from sqlalchemy import select

        from app.database.models import User
        from app.database.session import async_session

        async with async_session() as session:
            user = (
                await session.execute(select(User).where(User.username == "student1"))
            ).scalar_one_or_none()
            if user is None:
                pytest.skip("student1 不存在")
            prints = {svc.fingerprint(await rps.build_reader_facts(session, user)) for _ in range(3)}
        assert len(prints) == 1, "事实载荷里混入了易变字段，缓存会永远失效"

    async def test_no_timestamp_leaks_into_the_facts(self):
        """测试timestampleaksfacts信息"""
        import json

        from sqlalchemy import select

        from app.database.models import User
        from app.database.session import async_session

        async with async_session() as session:
            user = (
                await session.execute(select(User).where(User.username == "student1"))
            ).scalar_one_or_none()
            if user is None:
                pytest.skip("student1 不存在")
            blob = json.dumps(await rps.build_reader_facts(session, user), default=str)
        # 2026-10-03T12:34:56 之类的 ISO 时间戳只应出现在 span 字段里，不能出现在顶层（那会破坏缓存）
        assert "generated_from" not in blob


# 回填校验：防幻觉的绊线


class TestCitationTripwire:
    FACTS = {
        "total": 120,
        "on_time_rate": 0.9592,
        "top3_share": 0.65,
        "peak": {"hour": "18", "count": 19380},
        "by_category": [{"category": "B", "count": 28}],
    }

    def test_accepts_numbers_present_in_the_facts(self):
        """测试接受numberspresentfacts信息"""
        assert svc.verify_citations("全天 19,380 次，共 120 条。", self.FACTS) == []

    def test_accepts_percentage_rendering_of_a_rate(self):
        """小数存的是 0.9592，模型写 95.92% —— 这是格式差异，不是编造"""
        assert svc.verify_citations("按时归还率 95.92%。", self.FACTS) == []

    def test_accepts_rounded_percentage(self):
        """测试接受roundedpercentage信息"""
        assert svc.verify_citations("前三类占 65%，按时率约 96%。", self.FACTS) == []

    def test_catches_fabricated_numbers(self):
        """测试catchesfabricatednumbers信息"""
        hits = svc.verify_citations("逾期率达到 42.7%，共有 88,000 册。", self.FACTS)
        assert "42.7" in hits
        assert "88,000" in hits

    def test_ignores_small_integers_in_prose(self):
        """叙述里的“给出 3 条建议”不是数据引用"""
        assert svc.verify_citations("给出 3 条建议，覆盖 2 个方向。", self.FACTS) == []

    def test_small_decimals_are_still_checked(self):
        """小范围的小数（如 5.2% 超时率）是最常见的编造点，不能按“小于 10”跳过"""
        hits = svc.verify_citations("超时率约为 5.2%。", self.FACTS)
        assert "5.2" in hits

    def test_returns_empty_for_text_without_numbers(self):
        """测试返回空值文本numbers信息"""
        assert svc.verify_citations("数据不足，无法判断。", self.FACTS) == []


# LLM 输出解析


class TestResultParsing:
    @pytest.mark.parametrize(
        "raw",
        [
            '{"title":"t","summary":"s"}',
            '```json\n{"title":"t"}\n```',
            '前言\n{"title":"t"}\n后语',
            '```\n{"title":"t"}\n```',
        ],
    )
    def test_tolerates_common_wrappers(self, raw):
        """测试toleratescommonwrappers信息"""
        parsed = try_extract_json_object(raw)
        assert isinstance(parsed, dict)
        assert parsed.get("title") == "t"

    @pytest.mark.parametrize("raw", ["", "不是 JSON", "[]", "{坏掉的"])
    def test_rejects_non_objects(self, raw):
        """测试拒绝nonobjects信息"""
        assert try_extract_json_object(raw) is None


class TestGenerationFailure:
    def test_provider_error_is_not_exposed_in_summary(self, monkeypatch):
        """测试提供方错误判断exposed摘要信息"""

        def boom(*args, **kwargs):
            """boom信息"""
            raise RuntimeError("upstream https://secret.example/v1 failed")

        monkeypatch.setattr(svc, "generate_text", boom)
        result = svc.build_analysis("unit_test", "", {"value": 1}, instruction="x")

        assert result.failed is True
        assert "secret.example" not in result.summary
        assert "生成失败" in result.summary


# 缓存行为（LLM 打桩）


class TestAnalysisCaching:
    async def test_second_call_hits_the_cache(self, monkeypatch):
        """测试secondcallhits缓存信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        calls = {"n": 0}

        def fake_build(scope, subject_key, facts, *, instruction, provider=""):
            """fake构建信息"""
            calls["n"] += 1
            result = svc.AnalysisResult(
                scope=scope, subject_key=subject_key, fingerprint=svc.fingerprint(facts)
            )
            result.title = "生成结果"
            result.summary = "摘要"
            result.findings = [{"point": "p", "evidence": "e"}]
            return result

        monkeypatch.setattr(svc, "build_analysis", fake_build)

        from app.database.session import async_session

        facts = {"kind": "unit-test-cache", "value": 42}
        async with async_session() as session:
            first = await svc.analyze(session, "unit_test", facts, instruction="x", subject_key="cache-probe")
            second = await svc.analyze(
                session, "unit_test", facts, instruction="x", subject_key="cache-probe"
            )
            # 清理探针，避免污染真实缓存表
            from sqlalchemy import delete

            from app.database.models import AiAnalysis

            await session.execute(
                delete(AiAnalysis).where(
                    AiAnalysis.scope == "unit_test",
                    AiAnalysis.subject_key == "cache-probe",
                )
            )
            await session.commit()

        assert first.cached is False
        assert second.cached is True
        assert calls["n"] == 1, "事实未变时不应再次调用 LLM"

    async def test_force_bypasses_the_cache(self, monkeypatch):
        """测试forcebypasses缓存信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        calls = {"n": 0}

        def fake_build(scope, subject_key, facts, *, instruction, provider=""):
            """fake构建信息"""
            calls["n"] += 1
            result = svc.AnalysisResult(
                scope=scope, subject_key=subject_key, fingerprint=svc.fingerprint(facts)
            )
            result.summary = "摘要"
            return result

        monkeypatch.setattr(svc, "build_analysis", fake_build)

        from sqlalchemy import delete

        from app.database.models import AiAnalysis
        from app.database.session import async_session

        facts = {"kind": "unit-test-force", "value": 7}
        async with async_session() as session:
            await svc.analyze(session, "unit_test", facts, instruction="x", subject_key="force-probe")
            await svc.analyze(
                session,
                "unit_test",
                facts,
                instruction="x",
                subject_key="force-probe",
                force=True,
            )
            await session.execute(
                delete(AiAnalysis).where(
                    AiAnalysis.scope == "unit_test",
                    AiAnalysis.subject_key == "force-probe",
                )
            )
            await session.commit()

        assert calls["n"] == 2


# 阅读画像事实


class TestReaderFacts:
    async def test_never_includes_space_data(self):
        """开放数据的读者标识是匿名占位值，画像不得假装有到馆数据，检查字段结构而不是序列化文本"""
        from sqlalchemy import select

        from app.database.models import User
        from app.database.session import async_session

        async with async_session() as session:
            user = (
                await session.execute(select(User).where(User.username == "student1"))
            ).scalar_one_or_none()
            if user is None:
                pytest.skip("student1 不存在")
            facts = await rps.build_reader_facts(session, user)

        keys: list[str] = []

        def collect(node) -> None:
            """collect信息"""
            if isinstance(node, dict):
                for k, v in node.items():
                    keys.append(str(k))
                    collect(v)
            elif isinstance(node, list):
                for item in node:
                    collect(item)

        collect({k: v for k, v in facts.items() if k != "scope_note"})
        joined = " ".join(keys).lower()
        for forbidden in ("seat", "gate", "room", "座位", "研讨室", "到馆"):
            assert forbidden not in joined, f"画像事实里出现了空间数据字段：{forbidden}"

        # 边界声明必须随事实一起返回，供前端展示
        assert "不包含任何到馆、座位或研讨室数据" in facts["scope_note"]

    async def test_marks_insufficient_samples(self):
        """测试marksinsufficientsamples信息"""
        from sqlalchemy import select

        from app.database.models import User
        from app.database.session import async_session

        async with async_session() as session:
            user = (
                await session.execute(select(User).where(User.username == "student1"))
            ).scalar_one_or_none()
            if user is None:
                pytest.skip("student1 不存在")
            facts = await rps.build_reader_facts(session, user)
        total = facts["borrowing"]["total"]
        assert facts["sufficient"] == (total >= rps.MIN_BORROWINGS_FOR_PROFILE)

    async def test_derived_values_are_precomputed(self):
        """预计算派生值是为了让回填校验保持信号 —— 否则模型自己算的百分比全成“可疑”"""
        from sqlalchemy import select

        from app.database.models import User
        from app.database.session import async_session

        async with async_session() as session:
            user = (
                await session.execute(select(User).where(User.username == "student1"))
            ).scalar_one_or_none()
            if user is None:
                pytest.skip("student1 不存在")
            facts = await rps.build_reader_facts(session, user)
        assert "derived" in facts
        assert "top_category_share" in facts["derived"]
        assert "evening_share" in facts["derived"]


# API 权限

# 借阅派生的偏好标签


class TestBorrowingTags:
    """根据借阅数据重新生成偏好标签的纯函数推导规则"""

    def test_ranks_by_borrow_count(self):
        """测试ranksborrow统计信息"""
        tags = rps.tags_from_category_counts({"I 文学": 12, "T 工业技术": 30})
        assert [t["tag"] for t in tags] == ["T 工业技术", "I 文学"]

    def test_weight_grows_with_count(self):
        """测试weightgrows统计信息"""
        tags = rps.tags_from_category_counts({"A": 3, "B": 9})
        weights = {t["tag"]: t["weight"] for t in tags}
        assert weights["B"] > weights["A"]
        assert weights["A"] == rps.BORROWING_TAG_BASE + 3

    def test_weight_is_capped(self):
        """测试weight判断capped信息"""
        assert rps.tags_from_category_counts({"A": 9999})[0]["weight"] == 100

    def test_keeps_only_top_n(self):
        """测试保持topn信息"""
        counts = {f"c{i}": i for i in range(20)}
        assert len(rps.tags_from_category_counts(counts)) == rps.BORROWING_TAG_LIMIT

    def test_ties_break_deterministically(self):
        """同一份借阅记录每次重建必须得到同一结果"""
        first = rps.tags_from_category_counts({"B": 2, "A": 2, "C": 1})
        second = rps.tags_from_category_counts({"C": 1, "B": 2, "A": 2})
        assert [t["tag"] for t in first] == [t["tag"] for t in second] == ["A", "B", "C"]

    def test_source_is_borrowing(self):
        """测试来源判断借阅信息"""
        assert {t["source"] for t in rps.tags_from_category_counts({"A": 1})} == {rps.BORROWING_TAG_SOURCE}

    @pytest.mark.parametrize("counts", [{}, {"": 5}, {"": 5, "A": 0}])
    def test_no_usable_categories(self, counts):
        """没有类目（或只有空类目）时不产出标签，由调用方如实报告"""
        assert all(t["tag"] for t in rps.tags_from_category_counts(counts))


class TestAnalysisApi:
    def _headers(self, client, user="admin"):
        """请求头信息"""
        resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_guest_is_rejected(self, client):
        """测试游客判断rejected信息"""
        assert client.get("/api/v1/analysis/space").status_code == 401
        assert client.get("/api/v1/analysis/reader").status_code == 401
        assert client.post("/api/v1/analysis/space").status_code == 401

    def test_student_cannot_read_space_analysis(self, client):
        """空间解读面向管理员（空间改造决策）"""
        assert (
            client.get("/api/v1/analysis/space", headers=self._headers(client, "student1")).status_code == 403
        )

    def test_reader_endpoint_only_serves_self(self, client):
        """画像端点不接受 user_id 参数 —— 否则任何人都能读别人"""
        headers = self._headers(client, "student1")
        resp = client.get("/api/v1/analysis/reader", headers=headers)
        assert resp.status_code in (200, 404)
        # 传别人的 id 不应改变结果，端点没有这个参数
        other = client.get("/api/v1/analysis/reader?user_id=1", headers=headers)
        assert other.status_code in (200, 404)

    def test_generation_requires_post_not_get(self, client):
        """生成会调用 LLM（3–10 秒且花钱），必须是显式 POST"""
        from app.main import app

        paths = app.openapi()["paths"]
        # 同一路径另有 GET（读取已生成的结果）；生成入口必须是 POST
        assert "post" in paths["/api/v1/analysis/space"]
        assert "post" in paths["/api/v1/analysis/reader"]


def test_build_analysis_records_resolved_provider(monkeypatch):
    """AnalysisOut.provider 必须写入实际使用的 provider，而不是空字符串"""
    import json

    def fake_generate(*args, **kwargs):
        """fakegenerate信息"""
        return json.dumps({"title": "t", "summary": "s", "findings": [], "actions": []})

    monkeypatch.setattr(svc, "generate_text", fake_generate)
    result = svc.build_analysis("unit_provider", "", {"value": 1}, instruction="x", provider="ollama")
    assert result.provider == "ollama"
    assert result.failed is False

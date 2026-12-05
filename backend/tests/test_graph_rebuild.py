"""重抽关系的安全边界：确定性学人档案不走模型，模型坏 JSON 不清空旧图谱"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.database.models import KnowledgeTriple, SpecialCollectionItem
from app.database.session import async_session
from app.services import special_collection_service as scs
from app.services.special_collection import graph as sc_graph


class TestScholarDeterministicRebuild:
    def test_build_triples_from_item_uses_papers_and_institutions(self):
        """测试构建triples条目使用papersinstitutions信息"""
        item = SpecialCollectionItem(
            id=1,
            title="Yan, Chongling",
            creator="Yan, Chongling",
            collection_type="hongshu",
            source_url="libdata:scholar:yan",
            keywords={
                "institutions": ["Xiamen Univ", "Chinese Acad Sci"],
                "paper_count": 2,
            },
            content="Mangrove A | Wetlands | 2019\nMangrove B | Ecology | 2020",
        )
        triples = scs.build_scholar_triples_from_item(item)
        predicates = {triple.predicate for triple in triples}
        assert {"任职于", "发表", "刊载于", "发表日期"} <= predicates
        assert any(triple.object == "Xiamen Univ" for triple in triples)
        assert any(triple.object == "Mangrove A" for triple in triples)

    async def test_rebuild_uses_deterministic_rule_without_model(self, monkeypatch):
        """测试rebuild使用deterministicrule模型信息

        Args:
            monkeypatch: 参数值
        """
        async with async_session() as session:
            item = SpecialCollectionItem(
                title="Deterministic Scholar",
                creator="Deterministic Scholar",
                collection_type="hongshu",
                source_url="libdata:scholar:deterministic-test",
                keywords={"institutions": ["Xiamen Univ"]},
                content="Paper A | Journal A | 2019\nPaper B | Journal B | 2020",
            )
            session.add(item)
            await session.flush()
            session.add(
                KnowledgeTriple(
                    item_id=item.id,
                    subject="Deterministic Scholar",
                    predicate="旧关系",
                    object="旧对象",
                )
            )
            await session.commit()

            monkeypatch.setattr(
                sc_graph,
                "generate_text",
                lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应调用模型")),
            )
            written = await scs.rebuild_graph_for_item(session, item)
            assert written >= 4
            await session.refresh(item)
            rows = (
                (await session.execute(select(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id)))
                .scalars()
                .all()
            )
            predicates = {row.predicate for row in rows}
            assert "旧关系" not in predicates
            assert "任职于" in predicates
            assert "发表" in predicates

            await session.delete(item)
            await session.commit()


class TestFailedExtractionKeepsOldGraph:
    async def test_bad_json_raises_before_deleting_old_triples(self, graph_corpus, monkeypatch):
        """测试badJSON抛出beforedeletingoldtriples信息

        Args:
            graph_corpus: 参数值
            monkeypatch: 参数值
        """
        item_id = graph_corpus["item_ids"][0]
        async with async_session() as session:
            item = await session.get(SpecialCollectionItem, item_id)
            before = (
                (await session.execute(select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id)))
                .scalars()
                .all()
            )
            monkeypatch.setattr(sc_graph, "generate_text", lambda *args, **kwargs: "不是 JSON")
            with pytest.raises(ValueError):
                await scs.rebuild_graph_for_item(session, item)
            after = (
                (await session.execute(select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id)))
                .scalars()
                .all()
            )
            assert [row.id for row in after] == [row.id for row in before]

    def test_parse_failure_is_distinct_from_empty_result(self):
        """测试解析失败判断distinct空值结果"""
        assert scs._parse_triples("不是 JSON") is None
        assert scs._parse_triples("[]") == []

    def test_non_verbatim_evidence_is_dropped(self):
        """测试nonverbatimevidence判断dropped信息"""
        triples = [
            scs.Triple(subject="甲", predicate="位于", object="乙", source_span="原文里有"),
            scs.Triple(subject="甲", predicate="位于", object="丙", source_span="编造的依据"),
        ]
        verified = scs._verified_triples(triples, "原文里有这一句")
        assert [triple.object for triple in verified] == ["乙"]


class TestBatchRebuildErrorSanitization:
    """BE-03：批量重抽的 `errors[].error` 只放短类别文案，不带异常类名与 URL"""

    async def test_model_outage_maps_to_category_text(self, graph_corpus, monkeypatch):
        """测试模型outagemaps分类文本信息

        Args:
            graph_corpus: 参数值
            monkeypatch: 参数值

        Raises:
            httpx.ConnectError: 异常情形
        """
        from app.routers import special_collection as special_router

        async def failing_rebuild(session, item, **kwargs):
            """failingrebuild信息"""
            raise httpx.ConnectError("Connection reset by https://api.deepseek.com/v1/chat/completions")

        monkeypatch.setattr(scs, "rebuild_graph_for_item", failing_rebuild)
        result = await special_router._run_graph_rebuild_task("sanitization-test", None, 2000)
        assert result["items"] >= 1
        assert result["failed"] == result["items"]
        assert result["extracted"] == 0
        for row in result["errors"]:
            assert row["error"] == "模型服务不可用"
            assert "ConnectError" not in row["error"]
            assert "http" not in row["error"].lower()

    async def test_unexpected_error_maps_to_generic_text(self, graph_corpus, monkeypatch):
        """测试unexpected错误mapsgeneric文本信息

        Args:
            graph_corpus: 参数值
            monkeypatch: 参数值

        Raises:
            RuntimeError: 异常情形
        """
        from app.routers import special_collection as special_router

        async def failing_rebuild(session, item, **kwargs):
            """failingrebuild信息"""
            raise RuntimeError("boom https://internal.example/db/path")

        monkeypatch.setattr(scs, "rebuild_graph_for_item", failing_rebuild)
        result = await special_router._run_graph_rebuild_task("sanitization-test", None, 2000)
        assert result["failed"] >= 1
        for row in result["errors"]:
            assert row["error"] == "三元组抽取失败"
            assert "https://" not in row["error"]

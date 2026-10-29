"""
重抽关系的安全边界：确定性学人档案不走模型，模型坏 JSON 不清空旧图谱
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.database.models import KnowledgeTriple, SpecialCollectionItem
from app.database.session import async_session
from app.services import special_collection_service as scs


class TestScholarDeterministicRebuild:
    def test_build_triples_from_item_uses_papers_and_institutions(self):
        item = SpecialCollectionItem(
            id=1,
            title="Yan, Chongling",
            creator="Yan, Chongling",
            collection_type="hongshu",
            source_url="libdata:scholar:yan",
            keywords={"institutions": ["Xiamen Univ", "Chinese Acad Sci"], "paper_count": 2},
            content="Mangrove A | Wetlands | 2019\nMangrove B | Ecology | 2020",
        )
        triples = scs.build_scholar_triples_from_item(item)
        predicates = {triple.predicate for triple in triples}
        assert {"任职于", "发表", "刊载于", "发表日期"} <= predicates
        assert any(triple.object == "Xiamen Univ" for triple in triples)
        assert any(triple.object == "Mangrove A" for triple in triples)

    async def test_rebuild_uses_deterministic_rule_without_model(self, monkeypatch):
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
                scs,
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
        item_id = graph_corpus["item_ids"][0]
        async with async_session() as session:
            item = await session.get(SpecialCollectionItem, item_id)
            before = (
                (await session.execute(select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id)))
                .scalars()
                .all()
            )
            monkeypatch.setattr(scs, "generate_text", lambda *args, **kwargs: "不是 JSON")
            with pytest.raises(ValueError):
                await scs.rebuild_graph_for_item(session, item)
            after = (
                (await session.execute(select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id)))
                .scalars()
                .all()
            )
            assert [row.id for row in after] == [row.id for row in before]

    def test_parse_failure_is_distinct_from_empty_result(self):
        assert scs._parse_triples("不是 JSON") is None
        assert scs._parse_triples("[]") == []

    def test_non_verbatim_evidence_is_dropped(self):
        triples = [
            scs.Triple(subject="甲", predicate="位于", object="乙", source_span="原文里有"),
            scs.Triple(subject="甲", predicate="位于", object="丙", source_span="编造的依据"),
        ]
        verified = scs._verified_triples(triples, "原文里有这一句")
        assert [triple.object for triple in verified] == ["乙"]

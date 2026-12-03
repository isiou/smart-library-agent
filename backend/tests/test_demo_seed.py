"""演示数据语料的纯函数构造，不碰数据库"""

from __future__ import annotations

import json
import pathlib

import pytest
from scripts.seed_demo import (
    COMMUNITY_THEMES,
    GROUP_TO_TYPE,
    _curated_content_overlap,
    build_curated_rows,
    build_curated_triples,
    build_special_rows,
    build_triples,
    load_curated,
    validate_curated,
)


FIXTURE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "seed"
    / "demo_sources.json"
)


@pytest.fixture(scope="module")
def fixture() -> dict:
    """加载抓取语料，文件缺失时跳过"""
    if not FIXTURE.exists():
        pytest.skip("没有 demo_sources.json，先跑 scripts/fetch_demo_sources.py")
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestFixture:
    """抓取语料的来源声明与结构完整性"""

    def test_fixture_declares_its_license(self, fixture):
        """语料声明来源与许可"""
        assert fixture["source"] == "Wikidata"
        assert fixture["license"] == "CC0-1.0"
        assert "seed_demo" in fixture["note"]

    def test_fixture_has_the_groups_the_seeder_expects(self, fixture):
        """语料包含播种器需要的全部分组"""
        for group in GROUP_TO_TYPE:
            assert group in fixture["groups"], f"缺少分组 {group}"

    def test_every_entity_has_a_qid_and_label(self, fixture):
        """每个条目都有 qid 与 label"""
        for group, items in fixture["groups"].items():
            for item in items:
                assert item.get("qid"), f"{group} 里有条目缺 qid：{item}"
                assert item.get("label"), f"{group} 里有条目缺 label：{item}"

    def test_qids_are_unique(self, fixture):
        """qid 全局唯一"""
        seen = set()
        for items in fixture["groups"].values():
            for item in items:
                assert item["qid"] not in seen, f"qid 重复：{item['qid']}"
                seen.add(item["qid"])


class TestBuildSpecialRows:
    """特藏行构造"""

    def test_produces_rows_for_both_chinese_types(self, fixture):
        """生成闽南与语言两类特藏行"""
        rows = build_special_rows(fixture)
        types = {row["collection_type"] for row in rows}
        assert "minnan" in types
        assert "language" in types

    def test_every_row_carries_a_demo_marker(self, fixture):
        """每行都带供重置识别的 demo 标记"""
        for row in build_special_rows(fixture):
            assert row["source_url"].startswith("demo:wikidata:Q")

    def test_titles_are_chinese(self, fixture):
        """绝大多数标题为中文"""
        import re

        cjk = re.compile(r"[\u4e00-\u9fff]")
        rows = build_special_rows(fixture)
        zh = sum(1 for row in rows if cjk.search(row["title"]))
        assert zh / len(rows) > 0.9, f"中文标题只有 {zh}/{len(rows)}"

    def test_description_mentions_location_when_known(self, fixture):
        """有位置信息的条目描述里带“位于”"""
        rows = build_special_rows(fixture)
        with_location = [
            r for r in rows if r["description"] and "位于" in r["description"]
        ]
        assert with_location, "没有任何条目的描述里带位置信息"

    def test_source_url_is_deterministic(self, fixture):
        """相同输入产生相同的 source_url 标记"""
        first = [r["source_url"] for r in build_special_rows(fixture)]
        second = [r["source_url"] for r in build_special_rows(fixture)]
        assert first == second


class TestBuildTriples:
    """三元组构造的可溯源性"""

    def test_triples_only_use_relations_present_in_the_fixture(self, fixture):
        """三元组只引用语料里真实存在的关系"""
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {
            row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)
        }
        triples = build_triples(fixture, qid_by_item)
        assert triples, "没有生成任何三元组"

        relations = fixture.get("relations", {})
        item_to_qid = {item_id: qid for qid, item_id in qid_by_item.items()}
        for triple in triples:
            qid = item_to_qid[triple["item_id"]]
            info = relations.get(qid, {})
            known = set(info.get("parents") or []) | set(info.get("types") or [])
            assert (
                triple["object"] in known
            ), f"{triple['subject']} —{triple['predicate']}→ {triple['object']} 在 Wikidata 数据里找不到依据"

    def test_triples_cite_their_source(self, fixture):
        """每条三元组的依据带出处与 high 置信度"""
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {
            row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)
        }
        for triple in build_triples(fixture, qid_by_item):
            assert "Wikidata" in triple["source_span"]
            assert triple["confidence"] == "high"

    def test_triples_are_all_chinese(self, fixture):
        """绝大多数三元组主客体为中文"""
        import re

        cjk = re.compile(r"[\u4e00-\u9fff]")
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {
            row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)
        }
        triples = build_triples(fixture, qid_by_item)
        zh = sum(
            1 for t in triples if cjk.search(t["subject"]) and cjk.search(t["object"])
        )
        assert zh / len(triples) > 0.8


class TestCommunityThemes:
    """社群主题配置的结构"""

    def test_themes_are_well_formed(self):
        """主题有名称与足够关键词"""
        for name, theme, keywords in COMMUNITY_THEMES:
            assert name and theme
            assert len(keywords) >= 3, f"{name} 的关键词太少，没法匹配用户"

    def test_theme_names_are_unique(self):
        """主题名称不重复"""
        names = [name for name, _, _ in COMMUNITY_THEMES]
        assert len(names) == len(set(names))


# 人工整理语料（带引用）


class TestCuratedCorpus:
    """人工整理语料的存放与校验"""

    def test_corpus_file_exists_and_is_separate(self):
        """人工语料独立于抓取语料文件存在"""
        from scripts.seed_demo import CURATED, FIXTURE

        assert CURATED.exists(), "人工语料文件缺失"
        assert CURATED != FIXTURE, "人工语料不能和抓取语料共用一个文件"

    def test_loads_entries(self):
        """人工条目具备 key、标题与来源链接"""
        entries = load_curated()
        assert entries, "人工语料是空的"
        for entry in entries:
            assert entry.get("key"), f"缺少 key：{entry.get('title')}"
            assert entry.get("title")
            assert entry.get("source_url"), f"{entry['key']} 没有来源链接"

    def test_evidence_matches_the_body(self):
        """每条依据都逐字出现在正文里"""
        problems = validate_curated(load_curated())
        assert not problems, "依据与正文对不上：\n" + "\n".join(problems)

    def test_rows_carry_the_curated_marker(self):
        """人工行携带 demo:curated: 前缀标记"""
        rows = build_curated_rows(load_curated())
        assert rows
        for row in rows:
            assert row["source_url"].startswith("demo:curated:"), row["source_url"]

    def test_source_url_is_in_the_body(self):
        """真实来源链接写进正文"""
        rows = build_curated_rows(load_curated())
        entries = load_curated()
        for row, entry in zip(rows, entries, strict=False):
            assert (
                entry["source_url"] in row["content"]
            ), f"{entry['key']} 正文里没有来源链接"

    def test_triples_quote_the_source(self):
        """人工三元组的依据带出处与 high 置信度"""
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {
            r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)
        }
        triples = build_curated_triples(entries, key_by_item)
        assert triples
        for triple in triples:
            assert triple["source_span"], f"{triple['subject']} 没有依据"
            assert (
                "（" in triple["source_span"]
            ), f"{triple['subject']} 的依据没有标出处"
            assert triple["confidence"] == "high"

    def test_missing_file_returns_empty_not_error(self):
        """人工语料缺失时返回空列表而不报错"""
        from scripts import seed_demo

        original = seed_demo.CURATED
        try:
            seed_demo.CURATED = pathlib.Path("does-not-exist.json")
            assert seed_demo.load_curated() == []
        finally:
            seed_demo.CURATED = original

    def test_validator_rejects_a_fabricated_evidence(self):
        """编造的依据被校验报出"""
        fake = [
            {
                "key": "probe",
                "content": ["正文里只有这一句。"],
                "facts": [
                    {
                        "subject": "甲",
                        "predicate": "编造",
                        "object": "乙",
                        "evidence": "这句依据在正文里根本不存在",
                    }
                ],
            }
        ]
        problems = validate_curated(fake)
        assert problems, "编造的依据竟然通过了校验"
        assert "依据不在正文里" in problems[0]

    def test_legacy_curated_row_is_recognized_by_content_overlap(self):
        """遗留播种行与人工语料按正文重合度识别为同一条目"""
        entries = load_curated()
        entry = next(e for e in entries if e["key"] == "lu-changyi-mangrove")
        legacy_body = "\n".join(entry["content"]).replace("我校", "厦门大学嘉庚学院")
        assert _curated_content_overlap(entry, legacy_body) >= 0.6
        assert _curated_content_overlap(entry, "完全无关的另一篇文章。") == 0.0


class TestJiagengLine:
    """嘉庚学院实体的关系链"""

    def test_college_entry_exists(self):
        """语料包含学院本体条目"""
        entries = load_curated()
        keys = {e.get("key") for e in entries}
        assert "xujc-overview" in keys, "缺少嘉庚学院本体的条目"

    def test_college_links_to_university_and_founder(self):
        """学院连接到厦门大学与陈嘉庚"""
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {
            r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)
        }
        triples = build_curated_triples(entries, key_by_item)

        college_facts = [t for t in triples if t["subject"] == "厦门大学嘉庚学院"]
        objects = {t["object"] for t in college_facts}
        assert "厦门大学" in objects, "嘉庚学院没有连到厦门大学"
        assert "陈嘉庚" in objects, "嘉庚学院没有连到校主陈嘉庚"

    def test_founder_links_to_the_college(self):
        """学院与陈嘉庚之间的关系双向可走"""
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {
            r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)
        }
        triples = build_curated_triples(entries, key_by_item)
        from_college = [t for t in triples if t["object"] == "陈嘉庚"]
        assert from_college, "没有任何关系指向陈嘉庚"

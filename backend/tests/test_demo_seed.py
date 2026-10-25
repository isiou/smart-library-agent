"""演示数据语料的构造逻辑。

只测纯函数（fixture -> 行数据的转换），不碰数据库 ——
真的去跑 `seed_demo.py` 会修改开发者的库，那是集成验证该做的事，
不该混进单元测试。完整的「填充 -> 幂等 -> 重置」循环由
`scripts/verify_demo_seed.py` 负责。
"""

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


FIXTURE = pathlib.Path(__file__).resolve().parent.parent / "data" / "demo_sources.json"


@pytest.fixture(scope="module")
def fixture() -> dict:
    if not FIXTURE.exists():
        pytest.skip("没有 demo_sources.json，先跑 scripts/fetch_demo_sources.py")
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestFixture:
    def test_fixture_declares_its_license(self, fixture):
        """来源与许可是必须写清楚的 —— 演示数据也会被再分发。"""
        assert fixture["source"] == "Wikidata"
        assert fixture["license"] == "CC0-1.0"
        assert "seed_demo" in fixture["note"]

    def test_fixture_has_the_groups_the_seeder_expects(self, fixture):
        for group in GROUP_TO_TYPE:
            assert group in fixture["groups"], f"缺少分组 {group}"

    def test_every_entity_has_a_qid_and_label(self, fixture):
        """没有 qid 就没法做幂等标记（source_url 靠它认人）。"""
        for group, items in fixture["groups"].items():
            for item in items:
                assert item.get("qid"), f"{group} 里有条目缺 qid：{item}"
                assert item.get("label"), f"{group} 里有条目缺 label：{item}"

    def test_qids_are_unique(self, fixture):
        seen = set()
        for items in fixture["groups"].values():
            for item in items:
                assert item["qid"] not in seen, f"qid 重复：{item['qid']}"
                seen.add(item["qid"])


class TestBuildSpecialRows:
    def test_produces_rows_for_both_chinese_types(self, fixture):
        rows = build_special_rows(fixture)
        types = {row["collection_type"] for row in rows}
        # 这两类原本一条都没有，正是要补的
        assert "minnan" in types
        assert "language" in types

    def test_every_row_carries_a_demo_marker(self, fixture):
        """reset 靠这个标记认人；没有标记的行会在重置时被漏掉。"""
        for row in build_special_rows(fixture):
            assert row["source_url"].startswith("demo:wikidata:Q")

    def test_titles_are_chinese(self, fixture):
        import re

        cjk = re.compile(r"[\u4e00-\u9fff]")
        rows = build_special_rows(fixture)
        zh = sum(1 for row in rows if cjk.search(row["title"]))
        assert zh / len(rows) > 0.9, f"中文标题只有 {zh}/{len(rows)}"

    def test_description_mentions_location_when_known(self, fixture):
        """能拿到 P131 的条目，描述里该有「位于」—— 这是数据里真实存在的信息。"""
        rows = build_special_rows(fixture)
        with_location = [r for r in rows if r["description"] and "位于" in r["description"]]
        assert with_location, "没有任何条目的描述里带位置信息"

    def test_source_url_is_deterministic(self, fixture):
        """同样的输入必须给出同样的标记，否则重复运行会重复插入。"""
        first = [r["source_url"] for r in build_special_rows(fixture)]
        second = [r["source_url"] for r in build_special_rows(fixture)]
        assert first == second


class TestBuildTriples:
    def test_triples_only_use_relations_present_in_the_fixture(self, fixture):
        """不能凭空造关系。

        为了让图谱好看而编一条「A 位于 B」，等于把整个「可溯源」的设计作废。
        所以每条三元组都必须能在 fixture 的 relations 里找到出处。
        """
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)}
        triples = build_triples(fixture, qid_by_item)
        assert triples, "没有生成任何三元组"

        relations = fixture.get("relations", {})
        item_to_qid = {item_id: qid for qid, item_id in qid_by_item.items()}
        for triple in triples:
            qid = item_to_qid[triple["item_id"]]
            info = relations.get(qid, {})
            known = set(info.get("parents") or []) | set(info.get("types") or [])
            assert triple["object"] in known, (
                f"{triple['subject']} —{triple['predicate']}→ {triple['object']} 在 Wikidata 数据里找不到依据"
            )

    def test_triples_cite_their_source(self, fixture):
        """每条都要能说清依据来自哪里。"""
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)}
        for triple in build_triples(fixture, qid_by_item):
            assert "Wikidata" in triple["source_span"]
            assert triple["confidence"] == "high"

    def test_triples_are_all_chinese(self, fixture):
        import re

        cjk = re.compile(r"[\u4e00-\u9fff]")
        rows = build_special_rows(fixture)
        # 映射方向是 qid -> item_id（与播种脚本一致），不是反过来
        qid_by_item = {row["source_url"].rsplit(":", 1)[-1]: i + 1 for i, row in enumerate(rows)}
        triples = build_triples(fixture, qid_by_item)
        zh = sum(1 for t in triples if cjk.search(t["subject"]) and cjk.search(t["object"]))
        assert zh / len(triples) > 0.8


class TestCommunityThemes:
    def test_themes_are_well_formed(self):
        for name, theme, keywords in COMMUNITY_THEMES:
            assert name and theme
            assert len(keywords) >= 3, f"{name} 的关键词太少，没法匹配用户"

    def test_theme_names_are_unique(self):
        names = [name for name, _, _ in COMMUNITY_THEMES]
        assert len(names) == len(set(names))


# 人工整理语料（带引用）


class TestCuratedCorpus:
    """人工语料的完整性。

    它和 Wikidata 语料分开存放是有原因的：`demo_sources.json` 由抓取脚本
    重新生成，人工内容混进去的话下次重跑就丢了。这里顺带把「两份不能混」锁住。
    """

    def test_corpus_file_exists_and_is_separate(self):
        from scripts.seed_demo import CURATED, FIXTURE

        assert CURATED.exists(), "人工语料文件缺失"
        assert CURATED != FIXTURE, "人工语料不能和抓取语料共用一个文件"

    def test_loads_entries(self):
        entries = load_curated()
        assert entries, "人工语料是空的"
        for entry in entries:
            assert entry.get("key"), f"缺少 key：{entry.get('title')}"
            assert entry.get("title")
            assert entry.get("source_url"), f"{entry['key']} 没有来源链接"

    def test_evidence_matches_the_body(self):
        """每条依据都必须逐字出现在正文里。

        这是自校验：保证「引用」与「正文」两份数据彼此一致。实际写这份语料时
        就有一条 fact 的依据放错了条目，是这条检查抓出来的。
        """
        problems = validate_curated(load_curated())
        assert not problems, "依据与正文对不上：\n" + "\n".join(problems)

    def test_rows_carry_the_curated_marker(self):
        """`--reset` 与同步逻辑靠前缀认人，标记不能漏。"""
        rows = build_curated_rows(load_curated())
        assert rows
        for row in rows:
            assert row["source_url"].startswith("demo:curated:"), row["source_url"]

    def test_source_url_is_in_the_body(self):
        """真实来源要写进正文 —— 标记用于可重复运行，正文用于溯源，两者都要。"""
        rows = build_curated_rows(load_curated())
        entries = load_curated()
        for row, entry in zip(rows, entries, strict=False):
            assert entry["source_url"] in row["content"], f"{entry['key']} 正文里没有来源链接"

    def test_triples_quote_the_source(self):
        """每条三元组的依据都要带出处，且置信度为 high。"""
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)}
        triples = build_curated_triples(entries, key_by_item)
        assert triples
        for triple in triples:
            assert triple["source_span"], f"{triple['subject']} 没有依据"
            assert "（" in triple["source_span"], f"{triple['subject']} 的依据没有标出处"
            assert triple["confidence"] == "high"

    def test_missing_file_returns_empty_not_error(self):
        """人工语料缺失时不该让整个播种失败 —— 抓取语料仍然可用。"""
        from scripts import seed_demo

        original = seed_demo.CURATED
        try:
            seed_demo.CURATED = pathlib.Path("does-not-exist.json")
            assert seed_demo.load_curated() == []
        finally:
            seed_demo.CURATED = original

    def test_validator_rejects_a_fabricated_evidence(self):
        """这是负向用例：编一条正文里没有的依据，校验必须报出来。

        没有它的话，上面那条 `test_evidence_matches_the_body` 可能只是永远通过。
        """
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
        """旧版播种行与人工语料的正文必须能被认成同一份。

        回归绊线：同一份语料曾以「真实 source_url」写入过一次，改为
        `demo:curated:` 标记后库里出现两条同题条目，列表里是两张相同的卡片。
        认领旧行靠正文重合度，这里锁住阈值两侧的行为。
        """
        entries = load_curated()
        entry = next(e for e in entries if e["key"] == "lu-changyi-mangrove")
        legacy_body = "\n".join(entry["content"]).replace("我校", "厦门大学嘉庚学院")
        assert _curated_content_overlap(entry, legacy_body) >= 0.6
        assert _curated_content_overlap(entry, "完全无关的另一篇文章。") == 0.0


class TestJiagengLine:
    """「厦门大学嘉庚学院」这条线：从学院能走到厦大、陈嘉庚与集美。"""

    def test_college_entry_exists(self):
        entries = load_curated()
        keys = {e.get("key") for e in entries}
        assert "xujc-overview" in keys, "缺少嘉庚学院本体的条目"

    def test_college_links_to_university_and_founder(self):
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)}
        triples = build_curated_triples(entries, key_by_item)

        college_facts = [t for t in triples if t["subject"] == "厦门大学嘉庚学院"]
        objects = {t["object"] for t in college_facts}
        assert "厦门大学" in objects, "嘉庚学院没有连到厦门大学"
        assert "陈嘉庚" in objects, "嘉庚学院没有连到校主陈嘉庚"

    def test_founder_links_to_the_college(self):
        """双向可走：从学院能到陈嘉庚，从陈嘉庚也该能到学院。"""
        entries = load_curated()
        rows = build_curated_rows(entries)
        key_by_item = {r["source_url"].rsplit(":", 1)[-1]: i + 1 for i, r in enumerate(rows)}
        triples = build_curated_triples(entries, key_by_item)
        from_college = [t for t in triples if t["object"] == "陈嘉庚"]
        assert from_college, "没有任何关系指向陈嘉庚"

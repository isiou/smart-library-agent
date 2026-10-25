"""实体对齐的纯函数。

这些规则决定「同一个实体是不是一个节点」。名字归一化错一次，图谱就会裂成
两块，而构建、接口与前端都不会报错 —— 它们只会展示一张看起来正常、
实际上互相断开的图。
"""

from __future__ import annotations

from app.services.graph_alignment import (
    EntityResolver,
    canonical_kind,
    name_variants,
    normalize_entity_name,
)


class TestNormalizeEntityName:
    def test_traditional_is_converted(self):
        assert normalize_entity_name("陳嘉庚") == "陈嘉庚"
        assert normalize_entity_name("廈門大學") == "厦门大学"

    def test_honorific_suffix_is_removed(self):
        assert normalize_entity_name("陈嘉庚先生") == "陈嘉庚"
        assert normalize_entity_name("林巧稚教授") == "林巧稚"

    def test_whitespace_and_fullwidth_are_normalised(self):
        assert normalize_entity_name("  厦门  大学  ") == "厦门 大学"
        assert normalize_entity_name("ＡＢＣ") == "ABC"

    def test_blank_input(self):
        assert normalize_entity_name("") == ""
        assert normalize_entity_name(None) == ""

    def test_names_with_parentheses_are_not_stripped(self):
        """`Liu, Jingchun (1)` 是源数据里真实存在的另一个作者字符串，
        去掉括注会把它和 `Liu, Jingchun` 合并成一个人。"""
        assert normalize_entity_name("Liu, Jingchun (1)") == "Liu, Jingchun (1)"


class TestNameVariants:
    def test_variants_cover_simplified_traditional_and_honorific(self):
        variants = name_variants("陳嘉庚先生")
        assert "陈嘉庚" in variants
        assert "陳嘉庚先生" in variants

    def test_empty_input_has_no_variants(self):
        assert name_variants("") == set()


class TestCanonicalKind:
    def test_model_friendly_aliases_are_mapped(self):
        assert canonical_kind("organization") == "org"
        assert canonical_kind("institution") == "org"
        assert canonical_kind("location") == "place"
        assert canonical_kind("people") == "person"

    def test_unknown_kind_falls_back_to_concept(self):
        assert canonical_kind("planet") == "concept"
        assert canonical_kind(None) == "concept"


class TestEntityResolver:
    def test_alias_maps_to_canonical(self):
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        assert resolver.canonical("嘉庚学院") == "厦门大学嘉庚学院"

    def test_alias_chain_is_followed(self):
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院", "厦大嘉庚": "嘉庚学院"})
        assert resolver.canonical("厦大嘉庚") == "厦门大学嘉庚学院"

    def test_variants_include_alias_surfaces(self):
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        variants = resolver.variants("厦门大学嘉庚学院")
        assert "嘉庚学院" in variants
        assert "廈門大學嘉庚學院" in variants

    def test_aliases_of_lists_reverse_mapping(self):
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        assert resolver.aliases_of("厦门大学嘉庚学院") == ["嘉庚学院"]

    def test_alias_chain_is_included_in_variants_and_aliases(self):
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院", "厦大嘉庚": "嘉庚学院"})
        assert "厦大嘉庚" in resolver.variants("厦门大学嘉庚学院")
        assert set(resolver.aliases_of("厦门大学嘉庚学院")) == {"嘉庚学院", "厦大嘉庚"}

    def test_self_alias_is_ignored(self):
        resolver = EntityResolver({"厦门大学": "厦门大学"})
        assert resolver.canonical("厦门大学") == "厦门大学"
        assert resolver.aliases_of("厦门大学") == []


class TestReversibleVariants:
    def test_high_frequency_names_use_expected_traditional_forms(self):
        """台/钟 是多对一反向映射，不能落成 檯/鐘。"""
        variants = name_variants("台湾")
        assert "臺灣" in variants
        variants = name_variants("钟南山")
        assert "鍾南山" in variants

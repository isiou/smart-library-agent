"""实体对齐的纯函数：名字归一化、变体与别名解析"""

# 名字归一化必须一致，否则图谱裂成两块且各环节都不报错

from __future__ import annotations

from app.services.graph_alignment import (
    EntityResolver,
    canonical_kind,
    name_variants,
    normalize_entity_name,
)


class TestNormalizeEntityName:
    """实体名归一化"""

    def test_traditional_is_converted(self):
        """繁体转简体"""
        assert normalize_entity_name("陳嘉庚") == "陈嘉庚"
        assert normalize_entity_name("廈門大學") == "厦门大学"

    def test_honorific_suffix_is_removed(self):
        """去掉尊称后缀"""
        assert normalize_entity_name("陈嘉庚先生") == "陈嘉庚"
        assert normalize_entity_name("林巧稚教授") == "林巧稚"

    def test_whitespace_and_fullwidth_are_normalised(self):
        """空白与全角字符归一"""
        assert normalize_entity_name("  厦门  大学  ") == "厦门 大学"
        assert normalize_entity_name("ＡＢＣ") == "ABC"

    def test_blank_input(self):
        """空输入返回空串"""
        assert normalize_entity_name("") == ""
        assert normalize_entity_name(None) == ""

    def test_names_with_parentheses_are_not_stripped(self):
        """括注保留，不剥离"""
        assert normalize_entity_name("Liu, Jingchun (1)") == "Liu, Jingchun (1)"


class TestNameVariants:
    """名字变体生成"""

    def test_variants_cover_simplified_traditional_and_honorific(self):
        """变体覆盖简繁与尊称形式"""
        variants = name_variants("陳嘉庚先生")
        assert "陈嘉庚" in variants
        assert "陳嘉庚先生" in variants

    def test_empty_input_has_no_variants(self):
        """空输入没有变体"""
        assert name_variants("") == set()


class TestCanonicalKind:
    """实体类型归一"""

    def test_model_friendly_aliases_are_mapped(self):
        """模型友好的类型别名映射到规范值"""
        assert canonical_kind("organization") == "org"
        assert canonical_kind("institution") == "org"
        assert canonical_kind("location") == "place"
        assert canonical_kind("people") == "person"

    def test_unknown_kind_falls_back_to_concept(self):
        """未知类型退回 concept"""
        assert canonical_kind("planet") == "concept"
        assert canonical_kind(None) == "concept"


class TestEntityResolver:
    """别名解析与反查"""

    def test_alias_maps_to_canonical(self):
        """别名映射到规范名"""
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        assert resolver.canonical("嘉庚学院") == "厦门大学嘉庚学院"

    def test_alias_chain_is_followed(self):
        """别名链被传递解析"""
        resolver = EntityResolver(
            {"嘉庚学院": "厦门大学嘉庚学院", "厦大嘉庚": "嘉庚学院"}
        )
        assert resolver.canonical("厦大嘉庚") == "厦门大学嘉庚学院"

    def test_variants_include_alias_surfaces(self):
        """变体包含别名表面形式"""
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        variants = resolver.variants("厦门大学嘉庚学院")
        assert "嘉庚学院" in variants
        assert "廈門大學嘉庚學院" in variants

    def test_aliases_of_lists_reverse_mapping(self):
        """反查列出全部别名"""
        resolver = EntityResolver({"嘉庚学院": "厦门大学嘉庚学院"})
        assert resolver.aliases_of("厦门大学嘉庚学院") == ["嘉庚学院"]

    def test_alias_chain_is_included_in_variants_and_aliases(self):
        """别名链同时进入变体与反查"""
        resolver = EntityResolver(
            {"嘉庚学院": "厦门大学嘉庚学院", "厦大嘉庚": "嘉庚学院"}
        )
        assert "厦大嘉庚" in resolver.variants("厦门大学嘉庚学院")
        assert set(resolver.aliases_of("厦门大学嘉庚学院")) == {"嘉庚学院", "厦大嘉庚"}

    def test_self_alias_is_ignored(self):
        """自别名被忽略"""
        resolver = EntityResolver({"厦门大学": "厦门大学"})
        assert resolver.canonical("厦门大学") == "厦门大学"
        assert resolver.aliases_of("厦门大学") == []


class TestReversibleVariants:
    """多对一简繁映射的繁体变体"""

    def test_high_frequency_names_use_expected_traditional_forms(self):
        """多对一映射落成预期繁体形式"""
        variants = name_variants("台湾")
        assert "臺灣" in variants
        variants = name_variants("钟南山")
        assert "鍾南山" in variants

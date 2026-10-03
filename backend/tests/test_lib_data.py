"""图书馆开放数据导入的解析测试。

重点覆盖**两个实测踩出来的解析陷阱**，以及幂等键的规范化——这些是导入正确性的
关键，出错会静默产生错误的图谱（而不是报错）：

  1. 作者单位里，机构名在方括号**之后**，方括号里是作者名。
     第一版脚本按括号内提取，「高频机构」出来全是 `Lin, Boqiang` 这类人名。
  2. 「论文分类」列是**文献类型**（Article/Review/…），不是学科分类。
     导入代码不应把它当成学科写进图谱。

测试全部是纯函数，不碰网络、不碰数据库。
"""

import pytest

from app.services.lib_data_service import (
    Paper,
    Scholar,
    build_content,
    build_description,
    build_triples,
    external_key_for,
    group_by_scholar,
    normalize_author,
    parse_affiliations,
    parse_authors,
    parse_year,
)


# ============================================================
# 陷阱 1：机构名在方括号之后
# ============================================================

# 真实样例（来自 学者库数据.xlsx 第 1 行）
_REAL_AFFILIATION = (
    "[Guo, Weidong; Yang, Liyang; Hong, Huasheng; Stedmon, Colin A.; Wang, Fuli; "
    "Xu, Jing; Xie, Yuyuan] Xiamen Univ, State Key Lab Marine Environm Sci, "
    "Xiamen 361005, Fujian, Peoples R China; [Stedmon, Colin A.] Aarhus Univ, "
    "Dept Marine Ecol, Natl Environm Res Inst, DK-4000 Roskilde, Denmark"
)


class TestParseAffiliations:
    def test_extracts_institutions_not_author_names(self):
        """核心回归：结果必须是机构，不能是方括号里的人名。"""
        result = parse_affiliations(_REAL_AFFILIATION)
        assert result == ["Xiamen Univ", "Aarhus Univ"]

    def test_does_not_return_bracketed_authors(self):
        result = parse_affiliations(_REAL_AFFILIATION)
        for name in result:
            assert "Guo" not in name
            assert "Stedmon" not in name
            assert "Yang" not in name

    def test_reduces_to_leading_organisation(self):
        """「Xiamen Univ, State Key Lab..., Xiamen 361005, China」只取首段。"""
        result = parse_affiliations("[A, B] Xiamen Univ, State Key Lab, Xiamen 361005, China")
        assert result == ["Xiamen Univ"]

    def test_single_parenthesised_affiliation_without_brackets(self):
        """部分记录没有方括号，整段就是机构（如样例第 2 行）。"""
        result = parse_affiliations(
            "(1) State Key Laboratory of Marine Environmental Science, Xiamen University"
        )
        # 无方括号 -> 无匹配；调用方会得到空列表而不是垃圾数据。
        assert result == []

    def test_deduplicates_repeated_institutions(self):
        raw = "[A] Xiamen Univ, X; [B] Xiamen Univ, Y; [C] Fudan Univ, Z"
        assert parse_affiliations(raw) == ["Xiamen Univ", "Fudan Univ"]

    @pytest.mark.parametrize("raw", ["", "   ", None])
    def test_empty_input(self, raw):
        assert parse_affiliations(raw) == []

    def test_rejects_absurdly_long_org_names(self):
        raw = "[A] " + "X" * 200
        assert parse_affiliations(raw) == []


class TestParseAuthors:
    def test_splits_on_semicolon_only(self):
        """姓名内部有逗号（'Guo, W. D.'），因此只能用分号切分。"""
        assert parse_authors("Guo, W. D.; Yang, L. Y.; Hong, H. S.") == [
            "Guo, W. D",
            "Yang, L. Y",
            "Hong, H. S",
        ]

    def test_keeps_comma_inside_name(self):
        assert parse_authors("Lin, Boqiang") == ["Lin, Boqiang"]

    def test_handles_fullwidth_semicolon(self):
        assert parse_authors("张三；李四") == ["张三", "李四"]

    @pytest.mark.parametrize("raw", ["", "   ", None, ";;;"])
    def test_empty_input(self, raw):
        assert parse_authors(raw) == []

    def test_drops_overlong_entries(self):
        assert parse_authors("A" * 100 + "; Bob") == ["Bob"]


# ============================================================
# 幂等键
# ============================================================


class TestNormalizeAuthor:
    @pytest.mark.parametrize(
        "a,b",
        [
            ("Lin, Boqiang", "LIN, BOQIANG"),
            ("Lin, Boqiang", "Lin,Boqiang"),
            ("Lin, Boqiang", "Lin, Boqiang."),
            ("Wang, Y", "Wang,Y"),
        ],
    )
    def test_case_and_punctuation_insensitive(self, a, b):
        assert normalize_author(a) == normalize_author(b)

    def test_different_people_stay_different(self):
        assert normalize_author("Zhang, Jun") != normalize_author("Zhang, Rong")

    def test_key_is_stable_and_prefixed(self):
        key = external_key_for("Xia, Ningshao")
        assert key.startswith("libdata:scholar:")
        assert key == external_key_for("XIA, NINGSHao")  # 大小写不敏感 => 幂等


class TestParseYear:
    @pytest.mark.parametrize(
        "raw,expected",
        [("2011-03-20", "2011"), ("2011-02", "2011"), ("2020", "2020"), ("", ""), ("n.d.", "")],
    )
    def test_extracts_four_digit_year(self, raw, expected):
        assert parse_year(raw) == expected


# ============================================================
# 陷阱 2：文献类型不是学科
# ============================================================


class TestTriplesUseRealRelations:
    def _scholar(self) -> Scholar:
        paper = Paper(
            title="Assessing the dynamics of dissolved organic matter",
            authors=["Guo, Weidong", "Hong, Huasheng"],
            institutions=["Xiamen Univ"],
            journal="Marine Chemistry",
            doc_type="Article",  # 这是文献类型，不是学科
            year="2011",
        )
        return Scholar(display_name="Guo, Weidong", papers=[paper])

    def test_emits_expected_predicates(self):
        triples = build_triples(self._scholar())
        predicates = {t["predicate"] for t in triples}
        assert predicates == {"任职于", "发表", "刊载于", "发表日期"}

    def test_document_type_is_not_a_graph_relation(self):
        """「论文分类」不得作为学科关系进入图谱。"""
        triples = build_triples(self._scholar())
        for triple in triples:
            assert triple["predicate"] != "属于"
            assert triple["object"] != "Article"
            assert "学科" not in triple["predicate"]

    def test_every_triple_carries_source_span(self):
        """每条边都必须能溯源到原始字段值。"""
        for triple in build_triples(self._scholar()):
            assert triple["source_span"], f"{triple['predicate']} 缺少溯源信息"

    def test_relations_are_high_confidence_by_construction(self):
        """关系直接来自结构化列，不是模型抽取，因此不应该是 low/medium。"""
        for triple in build_triples(self._scholar()):
            assert triple["confidence"] == "high"

    def test_entity_types_are_meaningful(self):
        by_predicate = {t["predicate"]: t for t in build_triples(self._scholar())}
        assert by_predicate["任职于"]["subject_type"] == "person"
        assert by_predicate["任职于"]["object_type"] == "org"
        assert by_predicate["发表"]["object_type"] == "work"
        assert by_predicate["发表日期"]["object_type"] == "time"

    def test_title_length_is_capped(self):
        paper = Paper(
            title="T" * 500,
            authors=["A"],
            institutions=[],
            journal="J" * 500,
            doc_type="Article",
            year="2011",
        )
        scholar = Scholar(display_name="A", papers=[paper])
        for triple in build_triples(scholar):
            assert len(triple["subject"]) <= 200
            assert len(triple["object"]) <= 200

    def test_skips_paper_without_title(self):
        paper = Paper(title="", authors=["A"], institutions=[], journal="J", doc_type="", year="2011")
        scholar = Scholar(display_name="A", papers=[paper])
        predicates = [t["predicate"] for t in build_triples(scholar)]
        assert "发表" not in predicates


# ============================================================
# 分组与展示
# ============================================================


def _paper(title: str, authors: list[str], **kwargs) -> Paper:
    return Paper(
        title=title,
        authors=authors,
        institutions=kwargs.get("institutions", ["Xiamen Univ"]),
        journal=kwargs.get("journal", "J"),
        doc_type=kwargs.get("doc_type", "Article"),
        year=kwargs.get("year", "2015"),
    )


class TestGroupByScholar:
    def test_filters_below_threshold(self):
        papers = [_paper(f"P{i}", ["Prolific, A"]) for i in range(5)]
        papers.append(_paper("Solo", ["Onetime, B"]))
        scholars = group_by_scholar(papers, min_papers=5)
        names = [s.display_name for s in scholars]
        assert "Prolific, A" in names
        assert "Onetime, B" not in names

    def test_merges_name_variants(self):
        """同一人的大小写/标点变体必须合并成一位学人。"""
        papers = [_paper(f"P{i}", ["Lin, Boqiang"]) for i in range(3)]
        papers += [_paper(f"Q{i}", ["LIN, BOQIANG"]) for i in range(3)]
        scholars = group_by_scholar(papers, min_papers=5)
        assert len(scholars) == 1
        assert len(scholars[0].papers) == 6

    def test_counts_coauthored_papers_for_each_author(self):
        papers = [_paper(f"P{i}", ["A, One", "B, Two"]) for i in range(5)]
        scholars = group_by_scholar(papers, min_papers=5)
        assert len(scholars) == 2
        assert all(len(s.papers) == 5 for s in scholars)

    def test_empty_input(self):
        assert group_by_scholar([], min_papers=1) == []


class TestRendering:
    def _scholar(self) -> Scholar:
        papers = [
            _paper("T1", ["Guo, Weidong"], journal="Marine Chemistry", year="2011"),
            _paper("T2", ["Guo, Weidong"], journal="Marine Chemistry", year="2013"),
            _paper("T3", ["Guo, Weidong"], journal="PLOS ONE", year="2013"),
        ]
        return Scholar(display_name="Guo, Weidong", papers=papers)

    def test_description_summarises(self):
        text = build_description(self._scholar())
        assert "3 篇论文" in text
        assert "2011–2013" in text
        assert "Marine Chemistry" in text

    def test_content_lists_papers(self):
        content = build_content(self._scholar())
        assert "T1" in content and "T3" in content
        assert content.count("\n") == 2  # 3 lines

    def test_content_is_capped_and_says_so(self):
        scholar = Scholar(display_name="X", papers=[_paper(f"P{i}", ["X"]) for i in range(300)])
        content = build_content(scholar, limit=10)
        assert "另有 290 篇未列出" in content

    def test_journals_ranked_by_frequency(self):
        assert self._scholar().journals[0] == "Marine Chemistry"

    def test_institutions_deduplicated(self):
        papers = [_paper(f"P{i}", ["A"], institutions=["Xiamen Univ", "Fudan Univ"]) for i in range(3)]
        scholar = Scholar(display_name="A", papers=papers)
        assert scholar.institutions == ["Xiamen Univ", "Fudan Univ"]

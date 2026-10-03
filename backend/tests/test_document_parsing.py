"""Document pipeline unit tests: cleaning, JSON parsing strategies, dedup."""

from app.services.document_service import (
    DocumentService,
    _deduplicate_entries,
    _deduplicate_paragraphs,
    _fallback_split_entries,
    _parse_json_response,
    _try_json_parse,
)


class TestCleanText:
    def test_strips_page_numbers_and_rules(self):
        raw = "标题\n\n12\n\n----\n\n第 3 页\n\n正文内容"
        cleaned = DocumentService.clean_text(raw)
        assert "标题" in cleaned
        assert "正文内容" in cleaned
        assert "12" not in cleaned
        assert "----" not in cleaned
        assert "第 3 页" not in cleaned

    def test_removes_control_characters(self):
        assert "\x00" not in DocumentService.clean_text("a\x00b")

    def test_normalizes_fullwidth_to_halfwidth(self):
        # NFKC folds fullwidth ASCII onto its halfwidth form.
        assert "ABC" in DocumentService.clean_text("ＡＢＣ")

    def test_collapses_blank_line_runs(self):
        assert "\n\n\n" not in DocumentService.clean_text("a\n\n\n\n\nb")

    def test_standalone_years_are_treated_as_page_numbers(self):
        # Documents this behaviour rather than asserting it is desirable: any
        # bare 1-4 digit line is dropped, so a standalone year does not survive.
        assert "2024" not in DocumentService.clean_text("出版于\n2024\n年")

    def test_keeps_long_numeric_lines(self):
        # 5+ digits exceed the page-number pattern and must survive.
        assert "12345" in DocumentService.clean_text("编号\n12345\n结束")


class TestDocumentTypeDetection:
    def test_detects_faq(self):
        text = "问：怎么办证？\n问：开放时间？\n问：能借几本？"
        assert DocumentService._detect_document_type(text) == "faq"

    def test_detects_regulatory(self):
        text = "第一章 总则\n第一条 为规范管理……\n第二章 借阅"
        assert DocumentService._detect_document_type(text) == "regulatory"

    def test_defaults_otherwise(self):
        assert DocumentService._detect_document_type("普通的一段说明文字") == "default"


class TestTryJsonParse:
    def test_accepts_plain_array(self):
        assert _try_json_parse('[{"title": "t", "content": "c"}]') == [{"title": "t", "content": "c"}]

    def test_wraps_single_object(self):
        assert _try_json_parse('{"title": "t", "content": "c"}') == [{"title": "t", "content": "c"}]

    def test_returns_none_on_invalid_json(self):
        assert _try_json_parse("not json") is None

    def test_skips_entries_missing_fields(self):
        assert _try_json_parse('[{"title": "t"}, {"content": "c"}]') is None

    def test_skips_non_dict_entries(self):
        assert _try_json_parse('["nope", {"title": "t", "content": "c"}]') == [{"title": "t", "content": "c"}]


class TestParseJsonResponse:
    def test_strategy1_direct(self):
        assert _parse_json_response('[{"title": "a", "content": "b"}]')[0]["title"] == "a"

    def test_strategy2_fenced_block(self):
        text = '好的，结果如下：\n```json\n[{"title": "a", "content": "b"}]\n```\n完成'
        assert _parse_json_response(text)[0]["title"] == "a"

    def test_strategy3_bare_array_in_prose(self):
        text = '结果：[{"title": "a", "content": "b"}] 以上。'
        assert _parse_json_response(text)[0]["title"] == "a"

    def test_strategy4_dash_fallback(self):
        entries = _parse_json_response("第一个标题\n内容一\n---\n第二个标题\n内容二")
        assert [e["title"] for e in entries] == ["第一个标题", "第二个标题"]

    def test_empty_input(self):
        assert _parse_json_response("   ") == []


class TestFallbackSplit:
    def test_uses_first_line_as_title(self):
        assert _fallback_split_entries("T\nbody") == [{"title": "T", "content": "body"}]

    def test_synthesises_title_when_missing(self):
        entries = _fallback_split_entries("single line only")
        assert entries[0]["title"] == "single line only"


class TestDeduplicate:
    def test_entries_deduped_by_title_prefix(self):
        # The fingerprint is the first 30 characters, so titles that agree there
        # but differ later are considered the same entry.
        shared = "同" * 30
        entries = [
            {"title": shared + "后缀一", "content": "1"},
            {"title": shared + "后缀二", "content": "2"},
        ]
        assert len(_deduplicate_entries(entries)) == 1

    def test_entries_kept_when_titles_differ_within_prefix(self):
        entries = [
            {"title": "标题甲", "content": "1"},
            {"title": "标题乙", "content": "2"},
        ]
        assert len(_deduplicate_entries(entries)) == 2

    def test_paragraphs_deduped_by_prefix(self):
        long_a = "A" * 70 + " tail one"
        long_b = "A" * 70 + " tail two"
        assert len(_deduplicate_paragraphs([long_a, long_b])) == 1

    def test_blank_paragraphs_dropped(self):
        assert _deduplicate_paragraphs(["  ", "x"]) == ["x"]


class TestChunkDocument:
    def test_splits_long_text(self):
        chunks = DocumentService.chunk_document("句子。" * 400)
        assert len(chunks) > 1

    def test_empty_text_yields_no_chunks(self):
        assert DocumentService.chunk_document("") == []

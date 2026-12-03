"""文档处理管道：正文清洗、JSON 解析的多重策略与去重"""

from app.services.document_service import (
    DocumentService,
    _deduplicate_entries,
    _fallback_split_entries,
    _parse_json_response,
    _try_json_parse,
)


class TestCleanText:
    """文档正文的清洗规则"""

    def test_strips_page_numbers_and_rules(self):
        """去掉页码与分隔线"""
        raw = "标题\n\n12\n\n----\n\n第 3 页\n\n正文内容"
        cleaned = DocumentService.clean_text(raw)
        assert "标题" in cleaned
        assert "正文内容" in cleaned
        assert "12" not in cleaned
        assert "----" not in cleaned
        assert "第 3 页" not in cleaned

    def test_removes_control_characters(self):
        """去掉控制字符"""
        assert "\x00" not in DocumentService.clean_text("a\x00b")

    def test_normalizes_fullwidth_to_halfwidth(self):
        """全角 ASCII 折叠为半角"""
        # NFKC 会把全角 ASCII 折叠成对应的半角形式
        assert "ABC" in DocumentService.clean_text("ＡＢＣ")

    def test_collapses_blank_line_runs(self):
        """折叠连续空行"""
        assert "\n\n\n" not in DocumentService.clean_text("a\n\n\n\n\nb")

    def test_standalone_years_are_treated_as_page_numbers(self):
        """单独成行的裸数字按页码丢弃"""
        # 这条只记录当前行为，不代表它是对的：任何 1-4 位的裸数字行都会被当成页码丢掉，所以单独成行的年份活不下来
        assert "2024" not in DocumentService.clean_text("出版于\n2024\n年")

    def test_keeps_long_numeric_lines(self):
        """5 位以上数字行保留"""
        # 5 位以上超出页码模式，必须保留
        assert "12345" in DocumentService.clean_text("编号\n12345\n结束")


class TestDocumentTypeDetection:
    """文档类型探测"""

    def test_detects_faq(self):
        """问答体文本识别为 faq"""
        text = "问：怎么办证？\n问：开放时间？\n问：能借几本？"
        assert DocumentService._detect_document_type(text) == "faq"

    def test_detects_regulatory(self):
        """章节条款体文本识别为 regulatory"""
        text = "第一章 总则\n第一条 为规范管理……\n第二章 借阅"
        assert DocumentService._detect_document_type(text) == "regulatory"

    def test_defaults_otherwise(self):
        """普通文本退回 default"""
        assert DocumentService._detect_document_type("普通的一段说明文字") == "default"


class TestTryJsonParse:
    """严格 JSON 解析与条目校验"""

    def test_accepts_plain_array(self):
        """接受标准对象数组"""
        assert _try_json_parse('[{"title": "t", "content": "c"}]') == [
            {"title": "t", "content": "c"}
        ]

    def test_wraps_single_object(self):
        """单个对象包装成数组"""
        assert _try_json_parse('{"title": "t", "content": "c"}') == [
            {"title": "t", "content": "c"}
        ]

    def test_returns_none_on_invalid_json(self):
        """非法 JSON 返回 None"""
        assert _try_json_parse("not json") is None

    def test_skips_entries_missing_fields(self):
        """条目缺少必需字段时返回 None"""
        assert _try_json_parse('[{"title": "t"}, {"content": "c"}]') is None

    def test_skips_non_dict_entries(self):
        """跳过非对象条目"""
        assert _try_json_parse('["nope", {"title": "t", "content": "c"}]') == [
            {"title": "t", "content": "c"}
        ]


class TestParseJsonResponse:
    """模型输出的多策略解析"""

    def test_strategy1_direct(self):
        """策略一：直接解析 JSON"""
        assert (
            _parse_json_response('[{"title": "a", "content": "b"}]')[0]["title"] == "a"
        )

    def test_strategy2_fenced_block(self):
        """策略二：提取代码围栏中的 JSON"""
        text = '好的，结果如下：\n```json\n[{"title": "a", "content": "b"}]\n```\n完成'
        assert _parse_json_response(text)[0]["title"] == "a"

    def test_strategy3_bare_array_in_prose(self):
        """策略三：提取散文中的裸数组"""
        text = '结果：[{"title": "a", "content": "b"}] 以上。'
        assert _parse_json_response(text)[0]["title"] == "a"

    def test_strategy4_dash_fallback(self):
        """策略四：按分隔线切分条目"""
        entries = _parse_json_response("第一个标题\n内容一\n---\n第二个标题\n内容二")
        assert [e["title"] for e in entries] == ["第一个标题", "第二个标题"]

    def test_empty_input(self):
        """空输入返回空列表"""
        assert _parse_json_response("   ") == []


class TestFallbackSplit:
    """解析失败时的兜底切分"""

    def test_uses_first_line_as_title(self):
        """首行作为标题"""
        assert _fallback_split_entries("T\nbody") == [{"title": "T", "content": "body"}]

    def test_synthesises_title_when_missing(self):
        """没有标题时用正文合成标题"""
        entries = _fallback_split_entries("single line only")
        assert entries[0]["title"] == "single line only"


class TestDeduplicate:
    """按题名指纹去重"""

    def test_entries_deduped_by_title_prefix(self):
        """题名前 30 字相同视为同一条目"""
        # 指纹取题名前 30 个字符，所以前 30 位相同、后面才分叉的题名会被当成同一条
        shared = "同" * 30
        entries = [
            {"title": shared + "后缀一", "content": "1"},
            {"title": shared + "后缀二", "content": "2"},
        ]
        assert len(_deduplicate_entries(entries)) == 1

    def test_entries_kept_when_titles_differ_within_prefix(self):
        """前缀内不同的题名保留"""
        entries = [
            {"title": "标题甲", "content": "1"},
            {"title": "标题乙", "content": "2"},
        ]
        assert len(_deduplicate_entries(entries)) == 2


class TestChunkDocument:
    """文档分块"""

    def test_splits_long_text(self):
        """长文本切成多个分块"""
        chunks = DocumentService.chunk_document("句子。" * 400)
        assert len(chunks) > 1

    def test_empty_text_yields_no_chunks(self):
        """空文本不产生分块"""
        assert DocumentService.chunk_document("") == []


class TestRunLLM:
    """LLM 调用的专用执行器与超时"""

    async def test_uses_dedicated_executor(self):
        """LLM 调用运行在专用线程池"""
        import threading

        from app.utils.executors import run_llm

        name = await run_llm(lambda: threading.current_thread().name)
        assert name.startswith("llm")

    async def test_timeout_returns_readable_error(self, monkeypatch):
        """超时抛出可读的 LLMTimeoutError"""
        import time

        import pytest

        from app.utils import executors

        monkeypatch.setattr(executors, "LLM_TOTAL_TIMEOUT_SECONDS", 0.05)

        def slow():
            """超过超时阈值的慢函数桩"""
            time.sleep(0.3)
            return "late"

        with pytest.raises(executors.LLMTimeoutError, match="超时"):
            await executors.run_llm(slow)

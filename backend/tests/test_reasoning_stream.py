"""流式分片的文本抽取：回答与思考必须分开"""

# 回归绊线：思考混进回答不会报错，只是用户看到“我先想想……好，答案是……”；漏抽思考则是深度思考开着却什么都不显示

from __future__ import annotations

from langchain_core.messages import AIMessage

from app.services.agent_service import _extract_reasoning, _extract_text


def _chunk(*, content=None, reasoning: str | None = None) -> AIMessage:
    """分块信息"""
    kwargs = {"reasoning_content": reasoning} if reasoning is not None else {}
    return AIMessage(content=content if content is not None else "", additional_kwargs=kwargs)


class TestExtractReasoning:
    def test_reads_reasoning_from_additional_kwargs(self):
        """DeepSeek 的思考走 `additional_kwargs["reasoning_content"]`"""
        assert _extract_reasoning(_chunk(reasoning="先看题目")) == "先看题目"

    def test_reads_reasoning_content_block(self):
        """开了 output_version 的客户端会把思考放进 content 的内容块"""
        chunk = _chunk(content=[{"type": "reasoning", "text": "块里的推理"}])
        assert _extract_reasoning(chunk) == "块里的推理"

    def test_reads_thinking_content_block(self):
        """测试读取thinking内容块信息"""
        chunk = _chunk(content=[{"type": "thinking", "text": "另一种块名"}])
        assert _extract_reasoning(chunk) == "另一种块名"

    def test_reads_responses_reasoning_text_block(self):
        """Responses API 的 reasoning 块把文本放在 content 的 reasoning_text 子块"""
        chunk = _chunk(
            content=[
                {
                    "type": "reasoning",
                    "summary": [],
                    "content": [{"type": "reasoning_text", "text": "Responses 的推理"}],
                }
            ]
        )
        assert _extract_reasoning(chunk) == "Responses 的推理"

    def test_reads_responses_reasoning_summary_block(self):
        """测试读取responses推理摘要块信息"""
        chunk = _chunk(
            content=[
                {
                    "type": "reasoning",
                    "summary": [{"type": "summary_text", "text": "摘要推理"}],
                }
            ]
        )
        assert _extract_reasoning(chunk) == "摘要推理"

    def test_plain_chunk_has_no_reasoning(self):
        """测试plain分块判断推理信息"""
        assert _extract_reasoning(_chunk(content="普通回答")) == ""

    def test_text_blocks_are_not_mistaken_for_reasoning(self):
        """测试文本blocks判断mistaken推理信息"""
        chunk = _chunk(content=[{"type": "text", "text": "正文"}])
        assert _extract_reasoning(chunk) == ""

    def test_empty_reasoning_is_ignored(self):
        """测试空值推理判断ignored信息"""
        assert _extract_reasoning(_chunk(reasoning="")) == ""


class TestExtractText:
    def test_reads_plain_string_content(self):
        """测试读取plain字符串内容"""
        assert _extract_text(_chunk(content="你好")) == "你好"

    def test_reads_text_blocks(self):
        """测试读取文本blocks信息"""
        chunk = _chunk(content=[{"type": "text", "text": "一"}, "二"])
        assert _extract_text(chunk) == "一二"

    def test_reasoning_never_leaks_into_the_answer(self):
        """两个函数在同一个分片上必须各取各的 —— 这是“思考不混进回答”的唯一保障"""
        chunk = _chunk(content="答案", reasoning="内心独白")
        assert _extract_text(chunk) == "答案"
        assert _extract_reasoning(chunk) == "内心独白"

    def test_reasoning_block_is_skipped(self):
        """测试推理块判断skipped信息"""
        chunk = _chunk(content=[{"type": "reasoning", "text": "推理"}])
        assert _extract_text(chunk) == ""

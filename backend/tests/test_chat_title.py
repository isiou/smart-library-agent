"""
会话标题的输出清理与失败退路，空输入不调用模型
"""

from __future__ import annotations

import pytest

from app.services import chat_title_service as title_service


class TestCleanTitle:
    def test_strips_book_title_marks(self):
        assert title_service.clean_title("《闽南地方文献检索》") == "闽南地方文献检索"

    def test_strips_quotes_and_brackets(self):
        assert title_service.clean_title('"推荐科幻小说"') == "推荐科幻小说"
        assert title_service.clean_title("「借阅规则咨询」") == "借阅规则咨询"

    def test_strips_field_prefix(self):
        assert title_service.clean_title("标题：借阅规则咨询。") == "借阅规则咨询"
        assert title_service.clean_title("Title: 空间使用分析") == "空间使用分析"

    def test_collapses_whitespace_and_newlines(self):
        assert title_service.clean_title("  第一行\n第二行  ") == "第一行 第二行"

    @pytest.mark.parametrize("raw", ["", "   ", "\n", "标题：", "《》"])
    def test_empty_after_cleaning(self, raw):
        """
        清理后没有可用内容时返回空串，由调用方决定退路
        """
        assert title_service.clean_title(raw) == ""

    def test_truncates_to_the_limit(self):
        cleaned = title_service.clean_title("这是一个非常非常非常非常冗长的标题需要被截断处理")
        assert len(cleaned) == title_service.TITLE_MAX_CHARS

    def test_keeps_trailing_punctuation_out(self):
        assert title_service.clean_title("馆藏分析。") == "馆藏分析"
        assert title_service.clean_title("馆藏分析！") == "馆藏分析"


class TestFallbackTitle:
    def test_collapses_whitespace(self):
        assert title_service.fallback_title("  帮我找  几本书  ") == "帮我找 几本书"

    def test_caps_at_fifty_chars(self):
        long_message = "书" * 200
        assert len(title_service.fallback_title(long_message)) == 50

    def test_empty_input(self):
        assert title_service.fallback_title("") == ""
        assert title_service.fallback_title(None) == ""


class TestGenerateSessionTitle:
    async def test_empty_message_does_not_call_the_model(self):
        """
        空输入直接返回空串，不为空消息调用模型
        """
        assert await title_service.generate_session_title("   ") == ""
        assert await title_service.generate_session_title("") == ""


class TestSessionTimestamps:
    def test_session_times_are_beijing_aware(self, client, login_headers):
        """
        SSE 之外的时间也要带 +08:00；前端固定按北京时间分组
        """
        headers = login_headers(client, "admin")
        resp = client.post("/api/v1/chat/sessions", json={"title": "时区测试"}, headers=headers)
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["created_at"].endswith("+08:00")
        assert body["updated_at"].endswith("+08:00")

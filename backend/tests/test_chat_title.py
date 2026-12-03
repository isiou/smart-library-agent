"""会话标题的输出清理与失败退路，空输入不调用模型"""

from __future__ import annotations

import pytest

from app.services import chat_title_service as title_service


class TestCleanTitle:
    """模型输出标题的清理规则"""

    def test_strips_book_title_marks(self):
        """去掉书名号"""
        assert title_service.clean_title("《闽南地方文献检索》") == "闽南地方文献检索"

    def test_strips_quotes_and_brackets(self):
        """去掉包裹的引号与角括号"""
        assert title_service.clean_title('"推荐科幻小说"') == "推荐科幻小说"
        assert title_service.clean_title("「借阅规则咨询」") == "借阅规则咨询"

    def test_strips_field_prefix(self):
        """去掉标题：与 Title: 等字段前缀"""
        assert title_service.clean_title("标题：借阅规则咨询。") == "借阅规则咨询"
        assert title_service.clean_title("Title: 空间使用分析") == "空间使用分析"

    def test_collapses_whitespace_and_newlines(self):
        """空白与换行折叠为单个空格"""
        assert title_service.clean_title("  第一行\n第二行  ") == "第一行 第二行"

    @pytest.mark.parametrize("raw", ["", "   ", "\n", "标题：", "《》"])
    def test_empty_after_cleaning(self, raw):
        """清理后没有可用内容时返回空串"""
        assert title_service.clean_title(raw) == ""

    def test_truncates_to_the_limit(self):
        """超长标题按上限截断"""
        cleaned = title_service.clean_title(
            "这是一个非常非常非常非常冗长的标题需要被截断处理"
        )
        assert len(cleaned) == title_service.TITLE_MAX_CHARS

    def test_keeps_trailing_punctuation_out(self):
        """去掉末尾标点"""
        assert title_service.clean_title("馆藏分析。") == "馆藏分析"
        assert title_service.clean_title("馆藏分析！") == "馆藏分析"


class TestFallbackTitle:
    """首句截取的退路标题"""

    def test_collapses_whitespace(self):
        """退路标题折叠空白"""
        assert title_service.fallback_title("  帮我找  几本书  ") == "帮我找 几本书"

    def test_caps_at_fifty_chars(self):
        """退路标题最长 50 字"""
        long_message = "书" * 200
        assert len(title_service.fallback_title(long_message)) == 50

    def test_empty_input(self):
        """空输入返回空串"""
        assert title_service.fallback_title("") == ""
        assert title_service.fallback_title(None) == ""


class TestGenerateSessionTitle:
    """标题生成的模型调用边界"""

    async def test_empty_message_does_not_call_the_model(self):
        """空输入直接返回空串，不调用模型"""
        assert await title_service.generate_session_title("   ") == ""
        assert await title_service.generate_session_title("") == ""


class TestSessionTimestamps:
    """会话时间戳的时区表示"""

    def test_session_times_are_beijing_aware(self, client, login_headers):
        """会话创建与更新时间带 +08:00 后缀"""
        headers = login_headers(client, "admin")
        resp = client.post(
            "/api/v1/chat/sessions", json={"title": "时区测试"}, headers=headers
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["created_at"].endswith("+08:00")
        assert body["updated_at"].endswith("+08:00")

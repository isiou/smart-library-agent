"""会话标题生成。

守两件事：

1) 模型输出必须整理成可直接入库的标题。 模型经常带上书名号、引号、
   `标题：` 前缀或结尾句号；这些直接入库会让侧栏里出现《《…》》或「标题：…」。
2) 失败必须有退路。 标题是装饰性信息，模型不可用时退回「首句前 50 字」，
   侧栏里绝不会出现一条没有标题的会话。

`generate_session_title` 只在这里验证「空输入直接返回空、不调用模型」——
真实调用模型属于集成验证，不该混进离线单元测试。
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
        """清理后没有可用内容时返回空串，由调用方决定退路。"""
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
        """空输入直接返回空串 —— 不能为一条空消息去付一次模型调用。"""
        assert await title_service.generate_session_title("   ") == ""
        assert await title_service.generate_session_title("") == ""


class TestSessionTimestamps:
    def test_session_times_are_utc_aware(self, client, login_headers):
        """SSE 之外的时间也要带时区；否则前端会把 UTC 当成本地墙钟分组。"""
        headers = login_headers(client, "admin")
        resp = client.post("/api/v1/chat/sessions", json={"title": "时区测试"}, headers=headers)
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["created_at"].endswith(("Z", "+00:00"))
        assert body["updated_at"].endswith(("Z", "+00:00"))

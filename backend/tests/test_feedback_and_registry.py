"""Feedback matching and tool-registry drift guards."""

import pytest

from app.services.recommendation_feedback_service import (
    _normalize_recommended_books,
    title_matches_feedback,
)


class TestTitleMatching:
    @pytest.mark.parametrize(
        ("feedback", "stored"),
        [
            ("活着", "活着"),
            ("活着", "《活着》"),
            ("三体", "三体Ⅱ·黑暗森林"),
        ],
    )
    def test_matches(self, feedback, stored):
        assert title_matches_feedback(feedback, stored) is True

    @pytest.mark.parametrize(
        ("feedback", "stored"),
        [
            ("", "活着"),
            ("活着", ""),
            ("", ""),
            ("活着", "围城"),
        ],
    )
    def test_non_matches(self, feedback, stored):
        assert title_matches_feedback(feedback, stored) is False

    def test_whitespace_is_ignored(self):
        assert title_matches_feedback("  活着  ", " 活着 ") is True


class TestNormalizeRecommendedBooks:
    def test_non_list_becomes_empty(self):
        assert _normalize_recommended_books("nope") == []

    def test_strings_become_title_dicts(self):
        assert _normalize_recommended_books(["活着"]) == [{"title": "活着"}]

    def test_dicts_are_copied_not_aliased(self):
        source = [{"title": "活着"}]
        result = _normalize_recommended_books(source)
        result[0]["title"] = "changed"
        assert source[0]["title"] == "活着"


class TestToolRegistry:
    def test_registers_the_expected_tool_set(self):
        """Guards against drift between the registry, the prompt and the frontend.

        If a tool is added/removed/renamed, the system prompt's tool list and
        frontend ToolCallCard metadata must change too.
        """
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        names = {tool.name for tool in ToolRegistry.get_all()}

        assert names == {
            "get_current_datetime",
            "search_books",
            "get_book_detail",
            "get_book_location",
            "recommend_books",
            "search_knowledge_base",
            "search_books_online",
            "fetch_web_page",
            "remember_user_preference",
            "log_recommendation_feedback",
            # Tier 1.1 阅读推广智能体
            "generate_reading_promotion",
            # Tier 2.5 特藏数字人文
            "special_collection_search",
            # Tier 2.7 馆藏管理智能体
            "collection_insights",
            # 空间维度（大赛四大维度之一）
            "space_utilization",
            # 活动中心
            "list_activities",
            # 官网最新消息
            "search_latest_news",
        }

    def test_every_registered_tool_is_documented_in_the_prompt(self):
        """A tool the model is never told about will simply never be called."""
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        undocumented = [t.name for t in ToolRegistry.get_all() if t.name not in TOOL_GUIDANCE]
        assert not undocumented, f"tools missing from TOOL_GUIDANCE: {undocumented}"

    def test_every_registered_tool_appears_in_the_quick_reference(self, quick_reference_section):
        """The scenario table is what the model scans; body-only mentions are not enough."""
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        section = quick_reference_section(TOOL_GUIDANCE)
        missing = [t.name for t in ToolRegistry.get_all() if t.name not in section]
        assert not missing, f"tools missing from the quick-reference table: {missing}"

    def test_broad_activity_queries_use_both_sources(self, quick_reference_section):
        """“最近有什么活动”要同时覆盖活动中心与官网消息，不能被单工具路由吞掉。"""
        from app.prompts.chat_prompt import TOOL_GUIDANCE

        section = quick_reference_section(TOOL_GUIDANCE)
        assert "list_activities + search_latest_news" in section
        assert "近期活动与消息的合并检索" in TOOL_GUIDANCE

    def test_initialize_defaults_is_idempotent(self):
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        first = len(ToolRegistry.get_all())
        ToolRegistry.initialize_defaults()
        assert len(ToolRegistry.get_all()) == first

    def test_every_tool_has_a_description(self):
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        for tool in ToolRegistry.get_all():
            assert tool.description.strip(), f"{tool.name} has no description"

    def test_merged_rag_tool_accepts_scope(self):
        """search_knowledge_base absorbed query_regulations via a scope argument."""
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        tool = next(t for t in ToolRegistry.get_all() if t.name == "search_knowledge_base")
        assert set(tool.args) == {"query", "scope"}

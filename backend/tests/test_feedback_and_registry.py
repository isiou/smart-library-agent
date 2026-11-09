"""
反馈书名匹配，以及工具注册表、提示词与前端的防漂移守卫
"""

import re
from pathlib import Path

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
        """
        注册表、提示词与前端三份工具清单必须保持一致
        """
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        names = {tool.name for tool in ToolRegistry.get_all()}

        assert names == {
            "get_current_datetime",
            "ask_user",
            "search_books",
            "get_book_detail",
            "get_book_location",
            "recommend_books",
            "get_book_highlights",
            "search_knowledge_base",
            "search_books_online",
            "fetch_web_page",
            "remember_user_preference",
            "log_recommendation_feedback",
            # Tier 1.1 阅读推广智能体
            "generate_reading_promotion",
            # Tier 2.5 特藏数字人文
            "search_special_collections",
            # Tier 2.7 馆藏管理智能体
            "get_collection_insights",
            # 空间维度（大赛四大维度之一）
            "get_space_utilization",
            # 活动中心
            "list_activities",
            # 阅读活动档案
            "list_reading_activities",
            # 官网最新消息
            "search_latest_news",
            "get_latest_news_detail",
            # 读者账户、画像与学习社群
            "get_my_borrowing",
            "get_my_reading_profile",
            "find_reading_peers",
            "list_reading_communities",
            # 活动与特藏详情
            "get_activity_detail",
            "get_special_collection_detail",
            "get_scholar_profile",
            "list_special_exhibitions",
            "get_special_exhibition_detail",
        }

    def test_frontend_tool_meta_covers_every_tool(self):
        """
        `TOOL_META` 的键必须与注册表完全一致
        """
        # 回归绊线：原先只断言后端集合，前端漏配一个工具时测试仍全部通过，过程时间线会静默退化成“查询相关资料”
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        names = {tool.name for tool in ToolRegistry.get_all()}
        meta_path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "toolMeta.js"
        source = meta_path.read_text(encoding="utf-8")
        keys = set(re.findall(r"^\s{2}([a-z_]+):\s*\{", source, re.MULTILINE))
        assert keys == names

    def test_every_registered_tool_is_documented_in_the_prompt(self):
        """
        模型从没被告知存在的工具，就永远不会被调用
        """
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        undocumented = [t.name for t in ToolRegistry.get_all() if t.name not in TOOL_GUIDANCE]
        assert not undocumented, f"tools missing from TOOL_GUIDANCE: {undocumented}"

    def test_every_registered_tool_appears_in_the_quick_reference(self, quick_reference_section):
        """
        模型按“场景 → 工具速查”表选工具，只写进正文别处不算数
        """
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        section = quick_reference_section(TOOL_GUIDANCE)
        missing = [t.name for t in ToolRegistry.get_all() if t.name not in section]
        assert not missing, f"tools missing from the quick-reference table: {missing}"

    def test_broad_activity_queries_use_all_sources_and_current_time(self, quick_reference_section):
        """
        “最近有什么活动”要同时覆盖活动中心、官网消息与阅读活动档案，并先取当前时间
        """
        from app.prompts.chat_prompt import TOOL_GUIDANCE

        section = quick_reference_section(TOOL_GUIDANCE)
        assert "`get_current_datetime`" in section
        assert "`list_activities`" in section
        assert "`search_latest_news`" in section
        assert "`list_reading_activities`" in section
        assert "三路检索" in TOOL_GUIDANCE
        assert "两组" in TOOL_GUIDANCE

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
        """
        `query_regulations` 已被并入 `search_knowledge_base`，靠 `scope` 参数区分范围
        """
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        tool = next(t for t in ToolRegistry.get_all() if t.name == "search_knowledge_base")
        assert set(tool.args) == {"query", "scope"}

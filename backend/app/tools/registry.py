"""Tool registry.

LangChain's ``@tool`` derives ``tool.name`` from the function name, so the
``*_tool`` module-level aliases are only for import ergonomics.
"""

from langchain_core.tools import BaseTool


class ToolRegistry:
    _tools: dict[str, BaseTool] = {}

    @classmethod
    def register(cls, tool: BaseTool) -> None:
        cls._tools[tool.name] = tool

    @classmethod
    def get_all(cls) -> list[BaseTool]:
        return list(cls._tools.values())

    @classmethod
    def initialize_defaults(cls) -> None:
        """Register the default tool set. Idempotent (keyed by tool name)."""
        from app.tools.book_detail import book_detail_tool
        from app.tools.book_location import book_location_tool
        from app.tools.book_recommend import book_recommend_tool
        from app.tools.book_search import book_search_tool
        from app.tools.collection_management import collection_insights_tool
        from app.tools.knowledge_search import search_knowledge_base
        from app.tools.memory_tools import (
            log_recommendation_feedback_tool,
            remember_user_preference_tool,
        )
        from app.tools.online_search import online_search_tool
        from app.tools.reading_promotion import generate_reading_promotion_tool
        from app.tools.space_usage import space_utilization_tool
        from app.tools.special_collection import special_collection_search_tool
        from app.tools.utility_tools import get_current_datetime_tool

        for tool in (
            get_current_datetime_tool,
            book_search_tool,
            book_detail_tool,
            book_location_tool,
            book_recommend_tool,
            search_knowledge_base,
            online_search_tool,
            remember_user_preference_tool,
            log_recommendation_feedback_tool,
            generate_reading_promotion_tool,
            special_collection_search_tool,
            collection_insights_tool,
            space_utilization_tool,
        ):
            cls.register(tool)

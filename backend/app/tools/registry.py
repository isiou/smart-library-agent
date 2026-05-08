from langchain_core.tools import StructuredTool


class ToolRegistry:
    _tools: dict[str, StructuredTool] = {}

    @classmethod
    def register(cls, tool: StructuredTool):
        cls._tools[tool.name] = tool

    @classmethod
    def get_all(cls) -> list[StructuredTool]:
        return list(cls._tools.values())

    @classmethod
    def get_by_name(cls, name: str) -> StructuredTool | None:
        return cls._tools.get(name)

    @classmethod
    def initialize_defaults(cls):
        from app.tools.book_location import book_location_tool
        from app.tools.book_recommend import book_recommend_tool
        from app.tools.book_search import book_search_tool
        from app.tools.knowledge_search import search_knowledge_base
        from app.tools.memory_tools import (
            get_my_preferences_tool,
            log_recommendation_feedback_tool,
            remember_user_preference_tool,
        )
        from app.tools.online_search import online_search_tool
        from app.tools.regulation_query import regulation_query_tool
        from app.tools.utility_tools import get_current_datetime_tool

        cls.register(get_current_datetime_tool)
        cls.register(book_search_tool)
        cls.register(book_location_tool)
        cls.register(regulation_query_tool)
        cls.register(book_recommend_tool)
        cls.register(search_knowledge_base)
        cls.register(online_search_tool)
        cls.register(get_my_preferences_tool)
        cls.register(remember_user_preference_tool)
        cls.register(log_recommendation_feedback_tool)

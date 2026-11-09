"""工具注册表。

`@tool` 从函数名推导 `tool.name`，所以模块级的那些 `*_tool` 别名只是为了 import 顺手。

新增工具要同步三处，否则功能会静默失效：

  - 这里（`initialize_defaults`）
  - `app/prompts/chat_prompt.py` 的 `TOOL_GUIDANCE`，并且要出现在
    「场景 → 工具速查」那一段里 —— 模型没被告知的工具永远不会被调用
  - 前端 `src/utils/toolMeta.js` 的 `TOOL_META` —— 缺了元信息的工具会在对话里
    显示成原始函数名

`tests/test_feedback_and_registry.py` 断言工具名集合，并断言每个工具都进了速查表。
"""

from langchain_core.tools import BaseTool


class ToolRegistry:
    _tools: dict[str, BaseTool] = {}
    _default_descriptions: dict[str, str] = {}

    @classmethod
    def register(cls, tool: BaseTool) -> None:
        cls._tools[tool.name] = tool

    @classmethod
    def get_all(cls) -> list[BaseTool]:
        return list(cls._tools.values())

    @classmethod
    def initialize_defaults(cls) -> None:
        """注册默认工具集；按工具名建键，重复调用无副作用。"""
        from app.tools.activity import get_activity_detail_tool, list_activities
        from app.tools.ask_user import ask_user_tool
        from app.tools.book_detail import book_detail_tool
        from app.tools.book_highlights import get_book_highlights_tool
        from app.tools.book_location import book_location_tool
        from app.tools.book_recommend import book_recommend_tool
        from app.tools.book_search import book_search_tool
        from app.tools.collection_management import get_collection_insights_tool
        from app.tools.knowledge_search import search_knowledge_base
        from app.tools.latest_news import get_latest_news_detail_tool, search_latest_news
        from app.tools.memory_tools import (
            log_recommendation_feedback_tool,
            remember_user_preference_tool,
        )
        from app.tools.online_search import online_search_tool
        from app.tools.reader_tools import (
            find_reading_peers_tool,
            get_my_borrowing_tool,
            get_my_reading_profile_tool,
            list_reading_communities_tool,
        )
        from app.tools.reading_activities import list_reading_activities_tool
        from app.tools.reading_promotion import generate_reading_promotion_tool
        from app.tools.space_usage import get_space_utilization_tool
        from app.tools.special_collection import (
            get_scholar_profile_tool,
            get_special_collection_detail_tool,
            get_special_exhibition_detail_tool,
            list_special_exhibitions_tool,
            search_special_collections_tool,
        )
        from app.tools.utility_tools import get_current_datetime_tool
        from app.tools.web_fetch import fetch_web_page_tool

        book_tools = (
            book_search_tool,
            book_detail_tool,
            book_location_tool,
            book_recommend_tool,
        )
        for tool in (
            get_current_datetime_tool,
            ask_user_tool,
            *book_tools,
            get_book_highlights_tool,
            search_knowledge_base,
            search_latest_news,
            online_search_tool,
            fetch_web_page_tool,
            remember_user_preference_tool,
            log_recommendation_feedback_tool,
            generate_reading_promotion_tool,
            search_special_collections_tool,
            get_special_collection_detail_tool,
            get_scholar_profile_tool,
            list_special_exhibitions_tool,
            get_special_exhibition_detail_tool,
            get_collection_insights_tool,
            get_space_utilization_tool,
            list_activities,
            get_activity_detail_tool,
            list_reading_activities_tool,
            get_latest_news_detail_tool,
            get_my_borrowing_tool,
            get_my_reading_profile_tool,
            find_reading_peers_tool,
            list_reading_communities_tool,
        ):
            cls.register(tool)

        # 工具名在两种数据源下保持一致；只替换模型看到的描述，避免提示词、
        # 前端过程条和会话历史因为部署模式不同而出现两套工具名。
        from app.tools.book_descriptions import ONLINE_BOOK_TOOL_DESCRIPTIONS
        from app.tools.common import is_online_mode

        for tool in book_tools:
            cls._default_descriptions.setdefault(tool.name, tool.description)
            tool.description = (
                ONLINE_BOOK_TOOL_DESCRIPTIONS[tool.name]
                if is_online_mode()
                else cls._default_descriptions[tool.name]
            )

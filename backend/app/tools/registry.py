"""工具注册表：工具名即函数名，新增工具须同步注册表、`TOOL_GUIDANCE` 速查表与前端 `TOOL_META` 三处。"""

from collections.abc import Container

from langchain_core.tools import BaseTool


class ToolRegistry:
    """模型可见工具的注册表。"""

    _tools: dict[str, BaseTool] = {}
    _default_descriptions: dict[str, str] = {}

    @classmethod
    def register(cls, tool: BaseTool) -> None:
        """按 `tool.name` 注册一个工具。

        Args:
            tool: 要注册的工具实例。
        """
        cls._tools[tool.name] = tool

    @classmethod
    def get_all(cls, exclude: Container[str] = ()) -> list[BaseTool]:
        """返回全部已注册工具。

        Args:
            exclude: 需要摘掉的工具名；服务端联网模式用它隐藏本地联网工具。
        """
        if not exclude:
            return list(cls._tools.values())
        return [tool for tool in cls._tools.values() if tool.name not in exclude]

    @classmethod
    def initialize_defaults(cls) -> None:
        """注册默认工具集；按工具名建键，重复调用无副作用。"""
        from app.tools.activity import get_activity_detail, list_activities
        from app.tools.ask_user import ask_user
        from app.tools.book_detail import get_book_detail
        from app.tools.book_highlights import get_book_highlights
        from app.tools.book_location import get_book_location
        from app.tools.book_recommend import recommend_books
        from app.tools.book_search import search_books
        from app.tools.collection_management import get_collection_insights
        from app.tools.image_search import search_web_images
        from app.tools.knowledge_search import search_knowledge_base
        from app.tools.latest_news import get_latest_news_detail, search_latest_news
        from app.tools.library_workflow import get_library_workflow
        from app.tools.memory import (
            log_recommendation_feedback,
            remember_user_preference,
        )
        from app.tools.online_search import search_web
        from app.tools.reader import (
            find_reading_peers,
            get_my_borrowing,
            get_my_reading_profile,
            list_reading_communities,
        )
        from app.tools.reading_activities import list_reading_activities
        from app.tools.reading_promotion import generate_reading_promotion
        from app.tools.space_usage import get_space_utilization
        from app.tools.special_collection import (
            get_scholar_profile,
            get_special_collection_detail,
            get_special_exhibition_detail,
            list_special_exhibitions,
            search_special_collections,
        )
        from app.tools.svg_preview import render_svg
        from app.tools.utility import get_current_datetime
        from app.tools.web_fetch import fetch_web_page

        book_tools = (
            search_books,
            get_book_detail,
            get_book_location,
            recommend_books,
        )
        for tool in (
            get_current_datetime,
            ask_user,
            get_library_workflow,
            render_svg,
            *book_tools,
            get_book_highlights,
            search_knowledge_base,
            search_latest_news,
            search_web,
            search_web_images,
            fetch_web_page,
            remember_user_preference,
            log_recommendation_feedback,
            generate_reading_promotion,
            search_special_collections,
            get_special_collection_detail,
            get_scholar_profile,
            list_special_exhibitions,
            get_special_exhibition_detail,
            get_collection_insights,
            get_space_utilization,
            list_activities,
            get_activity_detail,
            list_reading_activities,
            get_latest_news_detail,
            get_my_borrowing,
            get_my_reading_profile,
            find_reading_peers,
            list_reading_communities,
        ):
            cls.register(tool)

        # 工具名在两种数据源下保持一致，只替换模型看到的描述。
        from app.tools.book_descriptions import ONLINE_BOOK_TOOL_DESCRIPTIONS
        from app.tools.common import is_online_mode

        for tool in book_tools:
            cls._default_descriptions.setdefault(tool.name, tool.description)
            tool.description = (
                ONLINE_BOOK_TOOL_DESCRIPTIONS[tool.name]
                if is_online_mode()
                else cls._default_descriptions[tool.name]
            )

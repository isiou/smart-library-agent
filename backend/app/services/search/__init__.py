"""联网搜索 Provider 与 DeepSeek 网页抓取。

Search Provider 就是普通的异步 HTTP 客户端，不需要容器
（早先硬依赖 SearXNG，等于为了回答「最近有什么科幻」也要先跑 Docker）。
由 ``SEARCH_PROVIDER`` 选择，见 ``factory.py``；Fetch 复用 DeepSeek 凭据，
见 ``deepseek.py``。
"""

from app.services.search.base import SearchProvider, SearchProviderError, SearchResult
from app.services.search.factory import get_search_provider


__all__ = ["SearchProvider", "SearchProviderError", "SearchResult", "get_search_provider"]

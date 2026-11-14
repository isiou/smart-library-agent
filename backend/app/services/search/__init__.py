"""联网搜索 Provider 与 DeepSeek 网页抓取。"""

from app.services.search.base import SearchProvider, SearchProviderError, SearchResult
from app.services.search.factory import get_search_provider


__all__ = [
    "SearchProvider",
    "SearchProviderError",
    "SearchResult",
    "get_search_provider",
]

"""联网搜索 Provider 与 DeepSeek 网页抓取。

Search Provider 就是普通的异步 HTTP 客户端，不需要容器，也不硬依赖任何外部服务。
由 `SEARCH_PROVIDER` 选择，见 `factory.py`；Fetch 复用 DeepSeek 凭据，见 `deepseek.py`。
"""

from app.services.search.base import SearchProvider, SearchProviderError, SearchResult
from app.services.search.factory import get_search_provider


__all__ = [
    "SearchProvider",
    "SearchProviderError",
    "SearchResult",
    "get_search_provider",
]

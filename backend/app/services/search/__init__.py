"""Online search providers.

Providers are plain async HTTP clients — no container (SearXNG was previously
required, which meant Docker just to answer "what's new in sci-fi?").
Selected with ``SEARCH_PROVIDER``; see ``factory.py``.
"""

from app.services.search.base import SearchProvider, SearchResult
from app.services.search.factory import get_search_provider


__all__ = ["SearchProvider", "SearchResult", "get_search_provider"]

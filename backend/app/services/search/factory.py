"""Search provider selection."""

from __future__ import annotations

import logging

from app.config import SEARCH_PROVIDER
from app.services.search.baidu import BaiduSearchProvider
from app.services.search.base import SearchProvider
from app.services.search.bocha import BochaSearchProvider
from app.services.search.searxng import SearxngSearchProvider


logger = logging.getLogger(__name__)

_PROVIDERS: dict[str, type[SearchProvider]] = {
    BochaSearchProvider.name: BochaSearchProvider,
    BaiduSearchProvider.name: BaiduSearchProvider,
    SearxngSearchProvider.name: SearxngSearchProvider,
}


def get_search_provider() -> SearchProvider | None:
    """Return the configured provider, or None if disabled/misconfigured.

    Returning None (rather than raising) lets the tool answer with actionable
    guidance instead of failing the whole agent turn.
    """
    if SEARCH_PROVIDER in ("none", "off", "disabled", ""):
        return None

    provider_cls = _PROVIDERS.get(SEARCH_PROVIDER)
    if provider_cls is None:
        logger.warning(
            "Unknown SEARCH_PROVIDER=%r; expected one of %s",
            SEARCH_PROVIDER,
            ", ".join(_PROVIDERS),
        )
        return None

    if not provider_cls.is_configured():
        logger.info(
            "SEARCH_PROVIDER=%s is not configured; online search is disabled",
            SEARCH_PROVIDER,
        )
        return None

    return provider_cls()

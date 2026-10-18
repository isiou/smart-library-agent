"""按 ``SEARCH_PROVIDER`` 选择联网搜索 Provider。"""

from __future__ import annotations

import logging

from app.config import SEARCH_PROVIDER
from app.services.search.baidu import BaiduSearchProvider
from app.services.search.base import SearchProvider
from app.services.search.bocha import BochaSearchProvider
from app.services.search.deepseek import DeepSeekSearchProvider
from app.services.search.searxng import SearxngSearchProvider


logger = logging.getLogger(__name__)

_PROVIDERS: dict[str, type[SearchProvider]] = {
    BochaSearchProvider.name: BochaSearchProvider,
    BaiduSearchProvider.name: BaiduSearchProvider,
    SearxngSearchProvider.name: SearxngSearchProvider,
    DeepSeekSearchProvider.name: DeepSeekSearchProvider,
}


def get_search_provider() -> SearchProvider | None:
    """返回当前配置的 Provider；未启用或未配置凭据时返回 None。

    返回 None（而不是抛异常）使工具能给出可操作的配置提示，
    而不是让整轮对话失败。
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
        logger.info("%s", provider_cls.configuration_hint())
        return None

    return provider_cls()

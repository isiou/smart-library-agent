"""在线 OPAC 目录的响应模型。

定义在 `app.services.catalog_models`；这里 re-export，供路由与 OpenAPI 使用。
"""

from __future__ import annotations

from app.services.catalog_models import (
    CatalogBook,
    CatalogConfig,
    CatalogFacet,
    CatalogFacetItem,
    CatalogHighlightGroup,
    CatalogHighlightItem,
    CatalogHighlightsResponse,
    CatalogHighlightSyncResult,
    CatalogHolding,
    CatalogOption,
    CatalogSearchResult,
)


__all__ = [
    "CatalogBook",
    "CatalogConfig",
    "CatalogFacet",
    "CatalogFacetItem",
    "CatalogHighlightGroup",
    "CatalogHighlightItem",
    "CatalogHighlightSyncResult",
    "CatalogHighlightsResponse",
    "CatalogHolding",
    "CatalogOption",
    "CatalogSearchResult",
]

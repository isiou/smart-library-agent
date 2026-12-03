"""在线 OPAC 目录领域模型"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CatalogOption(BaseModel):
    """可选检索字段或排序方式"""

    code: str
    label: str


class CatalogHolding(BaseModel):
    """OPAC 返回的一条馆藏复本"""

    call_no: str = ""
    barcode: str = ""
    volume: str = ""
    location: str = ""
    shelf: str = ""
    status: str = ""
    return_location: str = ""


class CatalogBook(BaseModel):
    """在线目录书目条目"""

    id: str
    marc_no: str
    title: str
    author: str = ""
    publisher: str = ""
    pub_year: str = ""
    isbn: str = ""
    call_no: str = ""
    category: str = ""
    doc_type: str = ""
    description: str = ""
    series: str = ""
    physical: str = ""
    subjects: str = ""
    source_url: str = ""
    shelf_address: str = ""
    status: str = ""
    total_holdings: int = 0
    available_holdings: int = 0
    holdings: list[CatalogHolding] = Field(default_factory=list)


class CatalogFacetItem(BaseModel):
    """分面取值及其命中数"""

    code: str
    name: str
    count: int


class CatalogFacet(BaseModel):
    """检索分面集合"""

    id: str
    label: str
    items: list[CatalogFacetItem] = Field(default_factory=list)


class CatalogSearchResult(BaseModel):
    """在线检索分页结果"""

    items: list[CatalogBook] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20
    facets: list[CatalogFacet] = Field(default_factory=list)


class CatalogConfig(BaseModel):
    """当前数据源与前端检索选项"""

    source: str
    online: bool
    label: str
    notice: str
    search_fields: list[CatalogOption] = Field(default_factory=list)
    sort_options: list[CatalogOption] = Field(default_factory=list)
    supports_categories: bool = False
    supports_browse_all: bool = False
    supports_stats: bool = False


class CatalogHighlightItem(BaseModel):
    """热门榜或书单条目"""

    source: str
    kind: str
    rank: int
    marc_no: str = ""
    title: str
    author: str = ""
    publisher: str = ""
    call_no: str = ""
    cover_url: str = ""
    source_url: str = ""
    metric_name: str = ""
    metric_value: str = ""
    summary: str = ""
    item_type: str = "book"
    published_at: str = ""


class CatalogHighlightGroup(BaseModel):
    """热门榜或书单栏目"""

    source: str
    kind: str
    label: str
    description: str = ""
    more_url: str = ""
    synced_at: str | None = None
    items: list[CatalogHighlightItem] = Field(default_factory=list)


class CatalogHighlightsResponse(BaseModel):
    """热门榜与书单快照响应"""

    groups: list[CatalogHighlightGroup] = Field(default_factory=list)
    latest_synced_at: str | None = None
    stale: bool = False


class CatalogHighlightSyncResult(BaseModel):
    """栏目抓取同步结果"""

    source: str
    kind: str
    status: str
    item_count: int
    error: str = ""

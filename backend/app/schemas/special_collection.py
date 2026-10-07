"""特藏数字人文与馆藏管理接口模型（Tier 2.5 / 2.7）。"""

from pydantic import BaseModel, Field


# ---------------- 特藏 ----------------
class SpecialCollectionCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    collection_type: str = Field(default="other", description="minnan / hongshu / language / other")
    creator: str | None = Field(None, max_length=120)
    era: str | None = Field(None, max_length=60)
    language: str = Field(default="zh", max_length=40)
    carrier: str | None = Field(None, max_length=40)
    description: str | None = None
    content: str | None = None
    source_url: str | None = Field(None, max_length=500)
    # Imported open-data records keep provenance in a structured JSON object;
    # administrators must be able to edit those records without losing shape.
    keywords: list[str] | dict | None = None


class SpecialCollectionUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    collection_type: str | None = None
    creator: str | None = Field(None, max_length=120)
    era: str | None = Field(None, max_length=60)
    language: str | None = Field(None, max_length=40)
    carrier: str | None = Field(None, max_length=40)
    description: str | None = None
    content: str | None = None
    source_url: str | None = Field(None, max_length=500)
    keywords: list[str] | dict | None = None


class SpecialCollectionOut(BaseModel):
    id: int
    title: str
    collection_type: str
    collection_type_label: str = ""
    creator: str | None = None
    era: str | None = None
    language: str | None = None
    carrier: str | None = None
    description: str | None = None
    content: str | None = None
    source_url: str | None = None
    # Two producers, two shapes:
    #   * manual entry / curation stores a list of tag strings
    #   * the 开放数据 import stores a dict (journals / institutions / paper_count / source)
    #     because that provenance is worth keeping structured.
    # Typed as a union rather than forcing one shape, since the column is JSON.
    keywords: list[str] | dict | None = None
    is_vectorized: bool = False
    status: str = "completed"
    triple_count: int = 0

    model_config = {"from_attributes": True}


class SpecialCollectionSearchOut(BaseModel):
    # 检索命中与详情（`GET /{item_id}`）返回的是同一个实体、同一组字段名，
    # 因此复用 `SpecialCollectionOut` 而不是另建一个平行模型。
    # 这里曾经是 `list[dict]`，而路由用 `.model_dump()` 构造它 —— 等于绕过
    # response_model 校验：同一实体在详情接口有校验、在检索接口没有。
    items: list[SpecialCollectionOut]
    total: int
    page: int


class SpecialCollectionImportRequest(BaseModel):
    """Import a WeChat article into 特藏 (reuses the hardened scraper)."""

    url: str | None = None
    content: str | None = None
    title: str | None = Field(None, max_length=200)
    collection_type: str = "other"
    creator: str | None = None
    era: str | None = None
    carrier: str | None = None


class TripleOut(BaseModel):
    id: int
    subject: str
    predicate: str
    object: str
    subject_type: str | None = None
    object_type: str | None = None
    confidence: str | None = None
    source_span: str | None = None
    item_id: int | None = None


class PaperOut(BaseModel):
    title: str
    venue: str = ""
    year: str = ""


class CountOut(BaseModel):
    name: str
    count: int


class PeerOut(BaseModel):
    item_id: int
    name: str
    shared_orgs: int


class ScholarProfileOut(BaseModel):
    """学者完整档案。

    **每个字段都必须在这里列全。** Pydantic 会静默丢弃模型里没有的键 ——
    `GraphStatsOut` 曾经漏了 `by_predicate`，于是前端筛选下拉框永远是空的，
    而接口返回 200、测试全绿。`test_scholar_profile_keys_match_schema` 锁住这一点。
    """

    item_id: int
    title: str
    creator: str | None = None
    era: str | None = None
    carrier: str | None = None
    language: str | None = None
    description: str | None = None
    source_url: str | None = None
    is_vectorized: bool = False
    paper_count: int = 0
    papers: list[PaperOut] = []
    year_min: str = ""
    year_max: str = ""
    year_distribution: list[CountOut] = []
    venues: list[CountOut] = []
    orgs: list[CountOut] = []
    peers: list[PeerOut] = []
    relations: list[TripleOut] = []


class GraphOut(BaseModel):
    nodes: list[dict]
    edges: list[dict]
    triple_count: int


class GraphStatsOut(BaseModel):
    items: int
    triples: int
    # 已建立向量索引的条数。**必须在这里显式声明** —— Pydantic 会静默丢弃模型里没有的键，
    # `by_predicate` 就这样消失过一次，导致筛选下拉框永远是空的。
    indexed: int = 0
    by_type: list[dict]
    top_subjects: list[dict]
    # The graph holds ~400k edges while one response caps at 1,000, so the UI needs the
    # relation-type breakdown to offer filters that actually make the graph renderable.
    # Without this field Pydantic silently drops it and the filter dropdown is empty.
    by_predicate: list[dict] = []


class CurationRequest(BaseModel):
    theme: str = Field(default="", max_length=200)
    collection_type: str | None = None


class ExhibitionOut(BaseModel):
    id: int
    title: str
    theme: str | None = None
    narrative: str | None = None
    provider: str | None = None
    stops: list[dict] = Field(default_factory=list)
    created_at: str | None = None


# ---------------- 馆藏管理 ----------------
class InsightOut(BaseModel):
    kind: str
    severity: str
    title: str
    detail: str | None = None
    evidence: dict | None = None


class InsightReportOut(BaseModel):
    generated_at: str
    total: int
    counts: dict
    items: list[InsightOut]

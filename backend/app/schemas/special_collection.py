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
    keywords: list[str] | None = None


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
    keywords: list[str] | None = None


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
    items: list[dict]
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


class GraphOut(BaseModel):
    nodes: list[dict]
    edges: list[dict]
    triple_count: int


class GraphStatsOut(BaseModel):
    items: int
    triples: int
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

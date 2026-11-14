"""特藏数字人文与馆藏分析的响应模型。"""

from pydantic import BaseModel, Field

from app.schemas.datetimes import LocalDatetimeOptional


# 特藏
class SpecialCollectionCreate(BaseModel):
    """录入特藏条目的请求体。"""

    title: str = Field(..., min_length=1, max_length=200)
    collection_type: str = Field(default="other", description="minnan / hongshu / language / other")
    creator: str | None = Field(None, max_length=120)
    era: str | None = Field(None, max_length=60)
    language: str = Field(default="zh", max_length=40)
    carrier: str | None = Field(None, max_length=40)
    description: str | None = None
    content: str | None = None
    source_url: str | None = Field(None, max_length=500)
    # 开放数据导入的记录把出处存成结构化 JSON 对象；管理员编辑这类记录时不能丢结构。
    keywords: list[str] | dict | None = None


class SpecialCollectionUpdate(BaseModel):
    """更新特藏条目的请求体。"""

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
    """一条特藏条目的响应结构。"""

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
    # 手工录入存标签列表，开放数据导入存 dict，列类型是 JSON 故用联合类型。
    keywords: list[str] | dict | None = None
    is_vectorized: bool = False
    # 只有开放数据导入的学人档案才走论文页，由来源前缀确定。
    is_scholar: bool = False
    status: str = "completed"
    archived_at: LocalDatetimeOptional = None
    archive_reason: str | None = None
    # 归档条目的清理前原文是否已保存；原文本身不随列表返回。
    has_content_archive: bool = False
    triple_count: int = 0

    model_config = {"from_attributes": True}


class SpecialCollectionStatusUpdate(BaseModel):
    """管理员归档 / 恢复一条特藏资料。"""

    status: str = Field(..., pattern="^(completed|archived)$")
    reason: str | None = Field(None, max_length=200)


class SpecialCollectionSearchOut(BaseModel):
    """特藏检索分页结果。"""

    items: list[SpecialCollectionOut]
    total: int
    page: int
    size: int = 20


class SpecialCollectionImportRequest(BaseModel):
    """把公众号文章或粘贴正文导入特藏的请求体。"""

    url: str | None = None
    content: str | None = None
    title: str | None = Field(None, max_length=200)
    collection_type: str = "other"
    creator: str | None = None
    era: str | None = None
    carrier: str | None = None


class TripleOut(BaseModel):
    """一条知识三元组。"""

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
    """学者档案里的一篇论文。"""

    title: str
    venue: str = ""
    year: str = ""


class CountOut(BaseModel):
    """一个名称及其计数。"""

    name: str
    count: int


class PeerOut(BaseModel):
    """一位同机构学人。"""

    item_id: int
    name: str
    shared_orgs: int


class ScholarProfileOut(BaseModel):
    """学者完整档案。"""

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
    """知识图谱邻接数据。"""

    nodes: list[dict]
    edges: list[dict]
    triple_count: int
    # 融合后的边数。`triple_count` 是原始行数，二者不等说明关系融合生效了。
    edge_count: int = 0
    fused: bool = True
    truncated: bool = False
    # 聚焦实体/关键词的跨资料摘要：命中的资料、关键词、类别、别名。
    focus: dict | None = None


class GraphStatsOut(BaseModel):
    """特藏知识图谱的聚合统计。"""

    items: int
    # 归档条目仍在库中，但不参与检索、图谱与策展。
    archived: int = 0
    triples: int
    indexed: int = 0
    by_type: list[dict]
    top_subjects: list[dict]
    by_predicate: list[dict] = []
    # 关键词聚焦的候选来源。
    top_keywords: list[dict] = []


class EntitySuggestionOut(BaseModel):
    """一个实体候选及其关联度。"""

    name: str
    count: int


class EntityAliasCreate(BaseModel):
    """登记实体别名的请求体。"""

    alias: str = Field(..., min_length=1, max_length=200)
    canonical: str = Field(..., min_length=1, max_length=200)
    kind: str | None = Field(None, max_length=30)
    note: str | None = Field(None, max_length=200)


class EntityAliasOut(BaseModel):
    """一条实体别名。"""

    id: int
    alias: str
    canonical: str
    kind: str | None = None
    note: str | None = None


class CurationRequest(BaseModel):
    """AI 辅助策展的请求体。"""

    # 主题与语义化描述共同交给模型：单靠一个主题词无法表达真实策展意图。
    theme: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    collection_type: str | None = None
    item_ids: list[int] = Field(default_factory=list)
    stop_count: int = Field(default=6, ge=3, le=12)


class CurationStopIn(BaseModel):
    """策展里的一个展项。"""

    item_id: int
    title: str | None = Field(None, max_length=200)
    caption: str | None = None
    section_index: int = Field(default=0, ge=0)


class ExhibitionUpdate(BaseModel):
    """更新展线元数据与展项的请求体。"""

    title: str | None = Field(None, min_length=1, max_length=200)
    subtitle: str | None = Field(None, max_length=300)
    period: str | None = Field(None, max_length=100)
    curator: str | None = Field(None, max_length=100)
    theme: str | None = Field(None, max_length=200)
    description: str | None = Field(None, max_length=2000)
    narrative: str | None = None
    tags: list[str] | None = None
    sections: list[dict] | None = None
    graph_nodes: list[dict] | None = None
    layout: dict | None = None
    sources: list[dict] | None = None
    stops: list[CurationStopIn] | None = None


class ExhibitionStatusUpdate(BaseModel):
    """展线状态流转的请求体。"""

    status: str = Field(..., pattern="^(draft|published|archived)$")


class ExhibitionOut(BaseModel):
    """一条展线的响应结构。"""

    id: int
    title: str
    subtitle: str | None = None
    period: str | None = None
    curator: str | None = None
    theme: str | None = None
    description: str | None = None
    narrative: str | None = None
    tags: list[str] = Field(default_factory=list)
    sections: list[dict] = Field(default_factory=list)
    graph_nodes: list[dict] = Field(default_factory=list)
    layout: dict = Field(default_factory=dict)
    sources: list[dict] = Field(default_factory=list)
    status: str = "draft"
    provider: str | None = None
    stops: list[dict] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


# 馆藏分析
class InsightOut(BaseModel):
    """一条馆藏分析结论。"""

    kind: str
    severity: str
    title: str
    detail: str | None = None
    evidence: dict | None = None


class InsightKindOut(BaseModel):
    """一个分析类别的元数据与口径文案。"""

    key: str
    label: str
    source: str
    source_label: str
    order: int
    hint: str
    description: str
    empty_text: str
    recompute_hint: str


class InsightReportOut(BaseModel):
    """馆藏分析报告。"""

    generated_at: str
    total: int
    counts: dict
    items: list[InsightOut]
    kinds: list[InsightKindOut] = Field(default_factory=list)
    ownership_note: str = ""
    limitation_note: str = ""


class CollectionOverviewOut(BaseModel):
    """馆藏与流通总量概览。"""

    total_books: int
    active_books: int
    borrow_records: int
    categories: int
    window_days: int

"""特藏数字人文与馆藏分析响应模型"""

from pydantic import BaseModel, Field

from app.schemas.datetimes import LocalDatetimeOptional


# 特藏资源模型
class SpecialCollectionCreate(BaseModel):
    """创建特藏条目请求体"""

    title: str = Field(..., min_length=1, max_length=200)
    collection_type: str = Field(
        default="other", description="minnan / hongshu / language / other"
    )
    creator: str | None = Field(None, max_length=120)
    era: str | None = Field(None, max_length=60)
    language: str = Field(default="zh", max_length=40)
    carrier: str | None = Field(None, max_length=40)
    description: str | None = None
    content: str | None = None
    source_url: str | None = Field(None, max_length=500)
    # 标签列表或开放数据来源字典
    keywords: list[str] | dict | None = None


class SpecialCollectionUpdate(BaseModel):
    """更新特藏条目请求体"""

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
    """特藏条目响应模型"""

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
    # 标签列表或开放数据元数据字典
    keywords: list[str] | dict | None = None
    is_vectorized: bool = False
    # 是否为开放数据导入的学人档案
    is_scholar: bool = False
    status: str = "completed"
    archived_at: LocalDatetimeOptional = None
    archive_reason: str | None = None
    # 是否保留归档前正文快照
    has_content_archive: bool = False
    triple_count: int = 0

    model_config = {"from_attributes": True}


class SpecialCollectionStatusUpdate(BaseModel):
    """更新特藏归档状态请求体"""

    status: str = Field(..., pattern="^(completed|archived)$")
    reason: str | None = Field(None, max_length=200)


class SpecialCollectionSearchOut(BaseModel):
    """特藏分页检索结果"""

    items: list[SpecialCollectionOut]
    total: int
    page: int
    size: int = 20


class SpecialCollectionImportRequest(BaseModel):
    """特藏文章或正文导入请求体"""

    url: str | None = None
    content: str | None = None
    title: str | None = Field(None, max_length=200)
    collection_type: str = "other"
    creator: str | None = None
    era: str | None = None
    carrier: str | None = None


class TripleOut(BaseModel):
    """知识三元组响应模型"""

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
    """学者发表论文条目"""

    title: str
    venue: str = ""
    year: str = ""


class CountOut(BaseModel):
    """名称计数统计项"""

    name: str
    count: int


class PeerOut(BaseModel):
    """同机构关联学者项"""

    item_id: int
    name: str
    shared_orgs: int


class ScholarProfileOut(BaseModel):
    """学人完整档案响应"""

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
    """知识图谱邻接数据响应"""

    nodes: list[dict]
    edges: list[dict]
    triple_count: int
    # 关系融合后的边数量
    edge_count: int = 0
    fused: bool = True
    truncated: bool = False
    # 聚焦实体的跨资料摘要统计
    focus: dict | None = None


class GraphStatsOut(BaseModel):
    """特藏知识图谱聚合统计"""

    items: int
    # 已归档条目计数
    archived: int = 0
    triples: int
    indexed: int = 0
    by_type: list[dict]
    top_subjects: list[dict]
    by_predicate: list[dict] = []
    # 关键词聚焦候选统计
    top_keywords: list[dict] = []


class EntitySuggestionOut(BaseModel):
    """实体补全候选条目"""

    name: str
    count: int


class EntityAliasCreate(BaseModel):
    """创建实体别名请求体"""

    alias: str = Field(..., min_length=1, max_length=200)
    canonical: str = Field(..., min_length=1, max_length=200)
    kind: str | None = Field(None, max_length=30)
    note: str | None = Field(None, max_length=200)


class EntityAliasOut(BaseModel):
    """实体别名响应模型"""

    id: int
    alias: str
    canonical: str
    kind: str | None = None
    note: str | None = None


class CurationRequest(BaseModel):
    """AI 虚拟策展生成请求体"""

    # 策展主题与意图说明
    theme: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    collection_type: str | None = None
    item_ids: list[int] = Field(default_factory=list)
    stop_count: int = Field(default=6, ge=3, le=12)


class CurationStopIn(BaseModel):
    """策展展项编辑输入"""

    item_id: int
    title: str | None = Field(None, max_length=200)
    caption: str | None = None
    section_index: int = Field(default=0, ge=0)


class ExhibitionUpdate(BaseModel):
    """更新虚拟展览请求体"""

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
    """更新虚拟展览发布状态请求体"""

    status: str = Field(..., pattern="^(draft|published|archived)$")


class ExhibitionOut(BaseModel):
    """虚拟展览响应模型"""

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


# 馆藏分析模型
class InsightOut(BaseModel):
    """单条馆藏分析洞察"""

    kind: str
    severity: str
    title: str
    detail: str | None = None
    evidence: dict | None = None


class InsightKindOut(BaseModel):
    """馆藏分析维度元数据"""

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
    """馆藏分析报告响应"""

    generated_at: str
    total: int
    counts: dict
    items: list[InsightOut]
    kinds: list[InsightKindOut] = Field(default_factory=list)
    ownership_note: str = ""
    limitation_note: str = ""


class CollectionOverviewOut(BaseModel):
    """馆藏与借阅总量概览"""

    total_books: int
    active_books: int
    borrow_records: int
    categories: int
    window_days: int

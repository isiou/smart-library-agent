"""特藏数字人文与馆藏管理接口模型（Tier 2.5 / 2.7）。"""

from pydantic import BaseModel, Field

from app.schemas.datetimes import LocalDatetimeOptional


# 特藏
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
    # 开放数据导入的记录把出处存成结构化 JSON 对象；管理员编辑这类记录时不能丢结构。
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
    # 两个生产者、两种形状：
    # - 手工录入与策展存标签字符串列表
    # - 开放数据导入存 dict（期刊 / 机构 / 论文数 / 出处），出处值得保留结构
    # 列类型是 JSON，所以用联合类型而不是强行统一成一种形状。
    keywords: list[str] | dict | None = None
    is_vectorized: bool = False
    # `collection_type == "hongshu"` 只说明类目；人工整理的红树人物条目正文是文章。
    # 只有开放数据导入的学人档案才走论文页，这个标记由来源前缀确定。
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
    # 检索命中与详情（`GET /{item_id}`）返回的是同一个实体、同一组字段名，
    # 因此复用 `SpecialCollectionOut` 而不是另建一个平行模型。
    # 这里曾经是 `list[dict]`，而路由用 `.model_dump()` 构造它 —— 等于绕过
    # response_model 校验：同一实体在详情接口有校验、在检索接口没有。
    items: list[SpecialCollectionOut]
    total: int
    page: int
    # 与统一分页外壳（PageOut）对齐：前端据此换算 totalPages。此前缺这个键，
    # 特藏检索是唯一一个"响应里有 page/total 却没有 size"的列表端点。
    size: int = 20


class SpecialCollectionImportRequest(BaseModel):
    """把一篇公众号文章导入特藏（复用同一套加固后的抓取实现）。"""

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

    每个字段都必须在这里列全：Pydantic 会静默丢弃模型里没有的键 ——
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
    # 融合后的边数。`triple_count` 是原始行数，二者不等说明关系融合生效了。
    edge_count: int = 0
    fused: bool = True
    truncated: bool = False
    # 聚焦实体/关键词的跨资料摘要：命中的资料、关键词、类别、别名。
    focus: dict | None = None


class GraphStatsOut(BaseModel):
    items: int
    # 归档条目仍在库中，但不参与检索、图谱与策展。分开计数让管理员知道清理的影响面。
    archived: int = 0
    triples: int
    # 已建立向量索引的条数。必须在这里显式声明 —— Pydantic 会静默丢弃模型里没有的键，
    # `by_predicate` 就这样消失过一次，导致筛选下拉框永远是空的。
    indexed: int = 0
    by_type: list[dict]
    top_subjects: list[dict]
    # 图谱有约 40 万条边而单次响应上限是 1000，前端要靠关系类型分布提供
    # 真正能把图渲染出来的筛选。少声明这个字段时 Pydantic 会静默丢弃，
    # 筛选下拉框永远是空的。
    by_predicate: list[dict] = []
    # 关键词聚焦的候选来源。少了它，用户只能凭记忆手输关键词。
    top_keywords: list[dict] = []


class EntitySuggestionOut(BaseModel):
    name: str
    count: int


class EntityAliasCreate(BaseModel):
    alias: str = Field(..., min_length=1, max_length=200)
    canonical: str = Field(..., min_length=1, max_length=200)
    kind: str | None = Field(None, max_length=30)
    note: str | None = Field(None, max_length=200)


class EntityAliasOut(BaseModel):
    id: int
    alias: str
    canonical: str
    kind: str | None = None
    note: str | None = None


class CurationRequest(BaseModel):
    # 主题与语义化描述共同交给模型：单靠一个主题词无法表达真实策展意图。
    theme: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    collection_type: str | None = None
    item_ids: list[int] = Field(default_factory=list)
    stop_count: int = Field(default=6, ge=3, le=12)


class CurationStopIn(BaseModel):
    item_id: int
    title: str | None = Field(None, max_length=200)
    caption: str | None = None
    section_index: int = Field(default=0, ge=0)


class ExhibitionUpdate(BaseModel):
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
    status: str = Field(..., pattern="^(draft|published|archived)$")


class ExhibitionOut(BaseModel):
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


# 馆藏管理
class InsightOut(BaseModel):
    kind: str
    severity: str
    title: str
    detail: str | None = None
    evidence: dict | None = None


class InsightKindOut(BaseModel):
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
    generated_at: str
    total: int
    counts: dict
    items: list[InsightOut]
    kinds: list[InsightKindOut] = Field(default_factory=list)
    ownership_note: str = ""
    limitation_note: str = ""


class CollectionOverviewOut(BaseModel):
    total_books: int
    active_books: int
    borrow_records: int
    categories: int
    window_days: int

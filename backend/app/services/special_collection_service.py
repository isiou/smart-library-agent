"""特藏数字人文（Tier 2.5）。

赛题方向「（三）2 数字人文与特藏活化」——围绕本校特色馆藏（闽南地方文献、
红树学人档案、语言文化资料），实现：
  1. 特藏的数字化整理与语义检索
  2. 历史文献的**知识图谱构建**
  3. **AI 辅助特藏展览策划**（虚拟策展）

Why this matters more than the other extensions: the competition repeatedly names the
library's own special collections (闽南地方文献 / 红树学人档案 / 语言文化) as the thing
that makes a proposal 嘉庚-specific. Without it the project reads as a generic library
chatbot that happens to be deployed here.

Design:
  * Special collections live in their own table *and* their own Chroma collection, so
    retrieval is scoped and generic FAQ text cannot dilute a 特藏 query.
  * The knowledge graph is stored relationally as triples. The corpus is small, SQLite
    is already the only database, and the frontend only needs an adjacency list —
    a graph database would add an operational dependency for no benefit here.
  * Triples carry ``source_span`` so every edge is traceable to the original text.
    Reviewers care about 可溯源, and it also makes hallucinated relations visible.

Blocking by design (embedding + LLM); callers use ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exhibition, ExhibitionStop, KnowledgeTriple, SpecialCollectionItem
from app.services.document_service import generate_text
from app.services.rag_service import RAGService


logger = logging.getLogger(__name__)

SPECIAL_COLLECTION_CHROMA = "special_collections"
# 批量索引时 body 的截断长度。学人记录的 content 是完整论文列表
# （中位 7,067 字符、最长 26,387），整篇嵌入实测仅 ~1 条/秒。
# 截断后仍保留研究方向的可检索性，成本降至数分之一。
BULK_EMBED_MAX_CONTENT = 2000


# 特藏类型
TYPE_MINNAN = "minnan"  # 闽南地方文献
TYPE_HONGSHU = "hongshu"  # 红树学人档案
TYPE_LANGUAGE = "language"  # 语言文化资料
TYPE_OTHER = "other"

COLLECTION_TYPES = {
    TYPE_MINNAN: "闽南地方文献",
    TYPE_HONGSHU: "红树学人档案",
    TYPE_LANGUAGE: "语言文化资料",
    TYPE_OTHER: "其他特藏",
}

ENTITY_TYPES = ("person", "place", "org", "work", "event", "time", "concept")


@dataclass
class Triple:
    subject: str
    predicate: str
    object: str
    subject_type: str = "concept"
    object_type: str = "concept"
    confidence: str = "medium"
    source_span: str = ""


# ============================================================
# 索引
# ============================================================


def build_item_text(item: SpecialCollectionItem, *, max_content_chars: int | None = None) -> str:
    """The text embedded for a special-collection item.

    Metadata is prefixed rather than appended so the embedding is dominated by the
    descriptive fields — a query like "红树学人 手稿" should match on the catalogue
    data even when the body text never repeats those words.

    ``max_content_chars`` truncates the body. The bulk-index path uses it: an imported
    学人 record's ``content`` is that scholar's **entire paper list**, and embedding tens
    of thousands of characters per record measured at ~1 record/s through Ollama
    (an estimated 2.8 hours for 10,417 records). Truncating to the first couple of
    thousand characters keeps topical matching — a scholar is still findable by their
    research area — at a fraction of the cost.
    """
    parts = [f"题名：{item.title}"]
    if item.creator:
        parts.append(f"责任者：{item.creator}")
    if item.era:
        parts.append(f"年代：{item.era}")
    if item.carrier:
        parts.append(f"载体：{item.carrier}")
    label = COLLECTION_TYPES.get(item.collection_type or TYPE_OTHER, "特藏")
    parts.append(f"特藏类别：{label}")
    if item.description:
        parts.append(f"提要：{item.description}")
    if item.content:
        content = item.content
        if max_content_chars is not None and len(content) > max_content_chars:
            content = content[:max_content_chars]
        parts.append(f"正文：{content}")
    return "\n".join(parts)


def index_item(item: SpecialCollectionItem, *, chunked: bool = True) -> int:
    """(Re)index one special-collection item. Returns vectors written.

    ``chunked=False`` embeds the item as a **single** vector. That matters for the
    bulk-imported 学人 records: their ``content`` is the scholar's full paper list, so
    chunking produced ~64 vectors each — 10,417 scholars became ~667,000 vectors, which
    is far too slow to embed through Ollama and is what destabilised the vector store
    (one 64-vector upsert into a fresh collection left its metadata segment and vector
    segment out of sync, and the collection became unreadable).

    One vector per scholar is also the right granularity: the search is over *scholars*,
    not individual papers — per-paper lookup is already served structurally by the
    knowledge graph.
    """
    return RAGService.replace_entry_vectors(
        entry_id=item.id,
        content=build_item_text(item, max_content_chars=None if chunked else BULK_EMBED_MAX_CONTENT),
        title=item.title,
        category=item.collection_type or TYPE_OTHER,
        source="special_collection",
        collection_name=SPECIAL_COLLECTION_CHROMA,
        chunked=chunked,
    )


async def reindex_items(
    session: AsyncSession,
    *,
    limit: int | None = None,
    force: bool = False,
    batch_size: int = 200,
    progress=None,
) -> dict:
    """Build vector indexes for special-collection items in bulk.

    This fills a real gap: imported items arrive with ``is_vectorized=False``, and
    before this there was **no bulk path** — the only way was re-running the whole
    import, which re-parses the 9 MB spreadsheet to regenerate rows that are already
    correct. Knowledge entries and regulations already had ``reindex-all``; 特藏 did not,
    so the 10,417 imported 学人 items were invisible to semantic search.

    ``index_item`` goes through ``RAGService.replace_entry_vectors``, which embeds
    *before* deleting, so a failed embed never removes an item from retrieval.

    ChromaDB and the embedding call are synchronous, so each item runs in a worker
    thread — blocking the event loop here would stall every other request.

    ``chunked`` defaults to **False** for this bulk path; see ``index_item``. Chunking
    10,417 scholar records produced ~667,000 vectors and broke the vector store.
    """
    from sqlalchemy import select as _select

    stmt = _select(SpecialCollectionItem).order_by(SpecialCollectionItem.id)
    if not force:
        stmt = stmt.where(SpecialCollectionItem.is_vectorized.is_not(True))
    if limit:
        stmt = stmt.limit(limit)

    items = list((await session.execute(stmt)).scalars().all())
    total = len(items)
    stats = {"total": total, "indexed": 0, "skipped": 0, "errors": 0, "vectors": 0}

    if not total:
        return stats

    for done, item in enumerate(items, 1):
        try:
            written = await asyncio.to_thread(index_item, item, chunked=False)
        except Exception as exc:
            # One bad item must not abort a 10k-row rebuild.
            logger.warning("reindex failed for item %s: %s", item.id, exc)
            stats["errors"] += 1
        else:
            if written > 0:
                item.is_vectorized = True
                stats["indexed"] += 1
                stats["vectors"] += written
            else:
                item.is_vectorized = False
                stats["skipped"] += 1

        if done % batch_size == 0:
            await session.commit()
        if progress is not None:
            progress(done, total)

    await session.commit()
    return stats


def retrieve_special(query: str, *, top_k: int = 5) -> list[dict]:
    """Semantic search within 特藏 only."""
    from app.database.chroma import get_or_create_collection
    from app.services.embedding_service import EmbeddingService

    if not (query or "").strip():
        return []

    embedding = EmbeddingService.get_instance().embed(query)
    collection = get_or_create_collection(SPECIAL_COLLECTION_CHROMA)
    count = collection.count()
    if not count:
        return []

    result = collection.query(
        query_embeddings=[embedding],
        n_results=min(top_k, count),
        include=["documents", "metadatas", "distances"],
    )

    out: list[dict] = []
    docs = (result.get("documents") or [[]])[0]
    metas = (result.get("metadatas") or [[]])[0]
    dists = (result.get("distances") or [[]])[0]
    for doc, meta, dist in zip(docs, metas, dists, strict=False):
        meta = meta or {}
        out.append(
            {
                "item_id": meta.get("entry_id"),
                "title": meta.get("title") or "",
                "collection_type": COLLECTION_TYPES.get(
                    meta.get("category", TYPE_OTHER), meta.get("category", "")
                ),
                "snippet": (doc or "")[:300],
                # **不要把 L2 距离当成余弦相似度。**
                #
                # 集合是用 `get_or_create_collection(name)` 建的，没有指定
                # `hnsw:space`，所以 Chroma 用的是**默认的 L2（平方欧氏）距离**。
                # 而 bge-m3 的输出已经是单位向量（实测模长 1.0000），于是
                #     d = |a-b|^2 = 2 - 2·cos  =>  cos = 1 - d/2
                #
                # 原来写的是 `1 - d`。对一条真正相关的文档（d = 1.0747）它会算出
                # **-0.075** —— 界面上显示出负的「相似度」，而真实余弦是 0.463。
                "score": round(1.0 - float(dist) / 2.0, 3) if dist is not None else None,
            }
        )
    return out


# ============================================================
# 知识图谱：抽取
# ============================================================

_TRIPLE_SYSTEM = (
    "你是数字人文领域的知识抽取助手，负责从地方文献与档案文本中抽取结构化关系。\n"
    "输出要求：\n"
    "- 只输出 JSON 数组，不要任何解释文字、不要 Markdown 代码块围栏。\n"
    "- 每个元素形如："
    '{"subject":"…","predicate":"…","object":"…","subject_type":"…","object_type":"…","evidence":"…"}\n'
    f"- subject_type / object_type 只能取：{', '.join(ENTITY_TYPES)}\n"
    "- predicate 用简短中文动词或关系词，如：出生于、任职于、著有、收录于、创办、就读于、位于。\n"
    "- evidence 必须是原文中**逐字出现**的片段，用于溯源；找不到原文依据就不要输出这条。\n"
    "- 只抽取文本中明确支持的关系，不要推测，不要补充外部知识。\n"
    "- 最多输出 20 条，优先人物—地点、人物—机构、人物—著作、著作—年代这类关系。\n"
)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.MULTILINE)

# 谓词归一化表。
#
# 没有它，LLM 抽取会产生一堆近义谓词，图谱写出来是这样：
#     发表 116,844 · 发表日期 116,841 · 刊载于 116,840 · 任职于 50,892   ← 确定性生成，规范
#     发表于 15 · 著有 11 · 年代为 11 · 收录于 7 · 发表期刊为 3
#     特藏类别为 1 · 发表论文于 1 · 发表年份 1                          ← LLM 抽取，各写各的
# 结果是图谱筛选下拉框出现 8 个其实是同一类关系的选项。
#
# 注意：归一化只作用于 **LLM 抽取路径**（`_parse_triples`）。开放数据导入的三元组由
# `lib_data_service.build_triples()` 确定性生成，本来就是规范的，不必也不应改写 ——
# 改写会让 40 万条已入库数据与文档里的数字对不上。
PREDICATE_ALIASES = {
    # 发表 / 刊载
    "发表于": "发表",
    "发表论文于": "发表",
    "发表期刊为": "刊载于",
    "刊载": "刊载于",
    "刊登于": "刊载于",
    "发表在": "刊载于",
    # 任职
    "任职": "任职于",
    "就职于": "任职于",
    "工作于": "任职于",
    "供职于": "任职于",
    # 著作
    "著作有": "著有",
    "撰写": "著有",
    "编著": "著有",
    # 时间
    "发表年份": "发表日期",
    "年份为": "发表日期",
    "年代": "年代为",
    # 收录
    "收录": "收录于",
    "收入": "收录于",
    # 类别
    "类别为": "特藏类别为",
    "属于": "特藏类别为",
}


def normalize_predicate(predicate: str) -> str:
    """Map a free-form relation onto the canonical vocabulary.

    Applied on the LLM extraction path only — see ``PREDICATE_ALIASES`` for why the
    deterministic import is deliberately left alone.
    """
    text = (predicate or "").strip()
    if not text:
        return ""
    if text in PREDICATE_ALIASES:
        return PREDICATE_ALIASES[text]
    # 去掉「为」「是」等尾部衬词后再查一次：「年份为」→「年份」。
    stripped = text.rstrip("为的是")
    return PREDICATE_ALIASES.get(stripped, text)


def _parse_triples(raw: str) -> list[Triple]:
    """Parse the model's JSON, tolerating code fences and stray prose."""
    text = _FENCE_RE.sub("", raw or "").strip()
    if not text:
        return []

    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Fall back to the first [...] block.
        start, end = text.find("["), text.rfind("]")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return []
    if not isinstance(data, list):
        return []

    out: list[Triple] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        subject = str(entry.get("subject") or "").strip()
        # Normalise before the emptiness check: an alias that maps to "" is malformed.
        predicate = normalize_predicate(str(entry.get("predicate") or ""))
        obj = str(entry.get("object") or "").strip()
        if not (subject and predicate and obj):
            continue
        if len(subject) > 200 or len(predicate) > 80 or len(obj) > 200:
            continue
        st = str(entry.get("subject_type") or "concept").strip().lower()
        ot = str(entry.get("object_type") or "concept").strip().lower()
        out.append(
            Triple(
                subject=subject,
                predicate=predicate,
                object=obj,
                subject_type=st if st in ENTITY_TYPES else "concept",
                object_type=ot if ot in ENTITY_TYPES else "concept",
                confidence=str(entry.get("confidence") or "medium").strip().lower()[:10],
                source_span=str(entry.get("evidence") or "").strip()[:1000],
            )
        )
    return out


def extract_triples_for_item(item: SpecialCollectionItem, *, provider: str = "") -> list[Triple]:
    """Run relation extraction over one item (blocking)."""
    body = build_item_text(item)
    if len(body.strip()) < 20:
        return []
    raw = generate_text(_TRIPLE_SYSTEM, body, provider=provider, temperature=0.1)
    return _parse_triples(raw)


async def rebuild_graph_for_item(
    session: AsyncSession,
    item: SpecialCollectionItem,
    *,
    provider: str = "",
) -> int:
    """Replace an item's triples. Returns how many are stored.

    Replaces rather than appends: re-running extraction would otherwise accumulate
    near-duplicates and the graph would drift from the text.
    """
    import asyncio

    triples = await asyncio.to_thread(extract_triples_for_item, item, provider=provider)

    await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
    for triple in triples:
        session.add(
            KnowledgeTriple(
                item_id=item.id,
                subject=triple.subject,
                predicate=triple.predicate,
                object=triple.object,
                subject_type=triple.subject_type,
                object_type=triple.object_type,
                confidence=triple.confidence,
                source_span=triple.source_span,
            )
        )
    await session.commit()
    logger.info("Item %s: %d triples", item.id, len(triples))
    return len(triples)


async def load_graph(
    session: AsyncSession,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
    predicate: str | None = None,
    subject: str | None = None,
    limit: int = 300,
) -> dict:
    """Adjacency data for the knowledge-graph visualisation.

    The graph holds ~403k edges while the API caps a response at 1,000 (default 300) —
    a browser cannot render more, and "show everything" would be unreadable anyway. The
    filters are therefore the feature, not a nicety: ``predicate`` narrows to one
    relation type (发表 / 刊载于 / 任职于 …), and ``subject`` zooms to one entity's
    ego-network. Both must be pushed into SQL — filtering 403k rows in Python after
    loading them would repeat the mistake that locked the database during the
    collection-analysis incident.
    """
    query = select(KnowledgeTriple)
    if item_id is not None:
        query = query.where(KnowledgeTriple.item_id == item_id)
    if collection_type:
        query = query.join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id).where(
            SpecialCollectionItem.collection_type == collection_type
        )
    if predicate:
        query = query.where(KnowledgeTriple.predicate == predicate)
    if subject:
        # Match either endpoint so one query gives the full ego-network.
        query = query.where((KnowledgeTriple.subject == subject) | (KnowledgeTriple.object == subject))
    query = query.order_by(KnowledgeTriple.id).limit(limit)

    triples = (await session.execute(query)).scalars().all()

    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    # **同一个实体必须只变成一个节点。**
    #
    # 节点 id 是 `{kind}:{name}`，而同一个名字在不同三元组里可能被标成不同类型 ——
    # 「厦门大学嘉庚学院」作为主语时是 `concept`（默认值），作为「图书馆 所属机构为 …」
    # 的宾语时是 `org`。于是同一实体裂成 `concept:厦门大学嘉庚学院` 与
    # `org:厦门大学嘉庚学院` 两个节点，图谱被切成两簇、看起来毫无关系 ——
    # 用户的原话是「信息怎么这么离散」。
    #
    # 名字本身就是这个图谱的身份（三元组存的是字符串，没有实体表）。
    # 所以先扫一遍，为每个名字挑一个**最具体**的类型，再用它建节点。
    #
    # 顺序是有意排的：具体类型优先于泛化的 `concept`。真出现同名异指
    # （比如既是地名又是人名）时会合并成一个 —— 这是刻意的取舍：
    # 合并偶尔会让两个实体挤在一起，而不合并会**静默切断**图谱。
    kind_rank = {
        "person": 6,
        "org": 5,
        "work": 4,
        "event": 3,
        "place": 2,
        "time": 1,
        "concept": 0,
    }

    best_kind: dict[str, str] = {}
    for triple in triples:
        for name, kind in (
            (triple.subject, triple.subject_type),
            (triple.object, triple.object_type),
        ):
            kind = kind or "concept"
            if kind_rank.get(kind, 0) > kind_rank.get(best_kind.get(name, ""), -1):
                best_kind[name] = kind

    def node(name: str) -> str:
        kind = best_kind.get(name, "concept")
        node_id = f"{kind}:{name}"
        if node_id not in nodes:
            nodes[node_id] = {
                "id": node_id,
                "label": name,
                "kind": kind,
                "degree": 0,
            }
        nodes[node_id]["degree"] += 1
        return node_id

    for triple in triples:
        source = node(triple.subject)
        target = node(triple.object)
        edges.append(
            {
                "source": source,
                "target": target,
                "label": triple.predicate,
                "item_id": triple.item_id,
                "confidence": triple.confidence,
                "evidence": triple.source_span,
            }
        )

    return {
        "nodes": sorted(nodes.values(), key=lambda n: n["degree"], reverse=True),
        "edges": edges,
        "triple_count": len(triples),
    }


async def normalize_all_predicates(session: AsyncSession) -> dict:
    """Rewrite non-canonical predicates in place.

    Cheaper and safer than re-extraction: re-running the LLM would cost a call per
    item and could change the relations themselves, while this only relabels the few
    rows whose predicate is a synonym. Deterministic rows already use the canonical
    vocabulary, so `normalize_predicate` leaves them untouched — which matters, since
    400k imported triples must keep matching the numbers in the docs.
    """
    from sqlalchemy import select as _select

    rows = (
        await session.execute(
            _select(KnowledgeTriple.id, KnowledgeTriple.predicate).where(
                KnowledgeTriple.predicate.is_not(None)
            )
        )
    ).all()

    changed = 0
    for row_id, predicate in rows:
        canonical = normalize_predicate(predicate)
        if canonical and canonical != predicate:
            await session.execute(
                KnowledgeTriple.__table__.update()
                .where(KnowledgeTriple.id == row_id)
                .values(predicate=canonical)
            )
            changed += 1

    await session.commit()
    return {"scanned": len(rows), "updated": changed}


async def graph_stats(session: AsyncSession) -> dict:
    total_items = (await session.execute(select(func.count(SpecialCollectionItem.id)))).scalar() or 0
    total_triples = (await session.execute(select(func.count(KnowledgeTriple.id)))).scalar() or 0

    by_type = (
        await session.execute(
            select(SpecialCollectionItem.collection_type, func.count(SpecialCollectionItem.id)).group_by(
                SpecialCollectionItem.collection_type
            )
        )
    ).all()

    # Only *people* may appear here. `subject` also holds paper titles (from the
    # 刊载于 / 发表日期 edges), so grouping on subject alone surfaced mega-author
    # papers instead of scholars — the Global Burden of Disease studies carry ~900
    # co-authors each and completely swamped the list.
    top_subjects = (
        await session.execute(
            select(KnowledgeTriple.subject, func.count(KnowledgeTriple.id).label("n"))
            .where(KnowledgeTriple.subject_type == "person")
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(10)
        )
    ).all()

    # The graph UI needs this to offer meaningful filters: with 403k edges the user
    # must narrow by relation type before anything is renderable.
    by_predicate = (
        await session.execute(
            select(KnowledgeTriple.predicate, func.count(KnowledgeTriple.id).label("n"))
            .group_by(KnowledgeTriple.predicate)
            .order_by(func.count(KnowledgeTriple.id).desc())
        )
    ).all()

    return {
        "items": total_items,
        "triples": total_triples,
        # 未索引的条数决定管理员要不要去点「建立向量索引」——
        # 导入只写 SQLite 行，索引必须显式触发，所以这个数字得让人看见。
        "indexed": (
            await session.execute(
                select(func.count())
                .select_from(SpecialCollectionItem)
                .where(SpecialCollectionItem.is_vectorized.is_(True))
            )
        ).scalar_one(),
        "by_type": [{"type": t, "label": COLLECTION_TYPES.get(t, t), "count": n} for t, n in by_type],
        "top_subjects": [{"name": s, "count": n} for s, n in top_subjects],
        "by_predicate": [{"predicate": p, "count": n} for p, n in by_predicate],
    }


# ============================================================
# 虚拟策展
# ============================================================

_CURATION_SYSTEM = (
    "你是图书馆特藏展览的策展人，擅长把地方文献组织成有叙事张力的展线。\n"
    "输出必须是 JSON 对象，不要任何解释文字、不要 Markdown 代码块围栏：\n"
    '{"title":"展览标题","theme":"一句话主题","narrative":"300-500 字策展叙述",'
    '"stops":[{"item_id":123,"title":"展项标题","caption":"80-150 字展项说明"}]}\n'
    "要求：\n"
    "- 只能使用给定藏品清单中的 item_id，不得虚构藏品。\n"
    "- stops 顺序即参观动线，要有起承转合：引入 → 展开 → 高潮 → 收束。\n"
    "- 展项说明要具体到该藏品的特征，不要写成通用套话。\n"
    "- 标题与主题需体现闽南/嘉庚文化语境。\n"
)


@dataclass
class CurationResult:
    title: str
    theme: str
    narrative: str
    stops: list[dict]


def _render_catalogue(items: list[SpecialCollectionItem]) -> str:
    lines = []
    for item in items:
        label = COLLECTION_TYPES.get(item.collection_type or TYPE_OTHER, "特藏")
        bits = [f"item_id={item.id}", f"题名：《{item.title}》", f"类别：{label}"]
        if item.creator:
            bits.append(f"责任者：{item.creator}")
        if item.era:
            bits.append(f"年代：{item.era}")
        if item.carrier:
            bits.append(f"载体：{item.carrier}")
        if item.description:
            bits.append(f"提要：{item.description[:120]}")
        lines.append("；".join(bits))
    return "\n".join(lines)


def _parse_curation(raw: str, valid_ids: set[int]) -> CurationResult | None:
    text = _FENCE_RE.sub("", raw or "").strip()
    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
    if not isinstance(data, dict):
        return None

    stops: list[dict] = []
    for raw_stop in data.get("stops") or []:
        if not isinstance(raw_stop, dict):
            continue
        try:
            item_id = int(raw_stop.get("item_id"))
        except (TypeError, ValueError):
            continue
        # Guard against invented ids — the prompt forbids them, but a model can slip.
        if item_id not in valid_ids:
            continue
        stops.append(
            {
                "item_id": item_id,
                "title": str(raw_stop.get("title") or "").strip()[:200],
                "caption": str(raw_stop.get("caption") or "").strip(),
            }
        )
    if not stops:
        return None

    return CurationResult(
        title=str(data.get("title") or "特藏专题展").strip()[:200],
        theme=str(data.get("theme") or "").strip()[:200],
        narrative=str(data.get("narrative") or "").strip(),
        stops=stops,
    )


async def generate_exhibition(
    session: AsyncSession,
    *,
    theme: str = "",
    collection_type: str | None = None,
    provider: str = "",
    user_id: int | None = None,
) -> Exhibition | None:
    """AI 辅助策展：pick items and build a route with a narrative."""
    import asyncio

    query = select(SpecialCollectionItem)
    if collection_type:
        query = query.where(SpecialCollectionItem.collection_type == collection_type)
    query = query.limit(40)
    items = (await session.execute(query)).scalars().all()
    if not items:
        return None

    catalogue = _render_catalogue(items)
    if theme.strip():
        catalogue = f"策展主题倾向：{theme.strip()}\n\n藏品清单：\n{catalogue}"
    else:
        catalogue = f"藏品清单：\n{catalogue}"

    raw = await asyncio.to_thread(
        generate_text, _CURATION_SYSTEM, catalogue, provider=provider, temperature=0.6
    )
    parsed = _parse_curation(raw, {item.id for item in items})
    if parsed is None:
        logger.warning("Curation output was not parseable")
        return None

    exhibition = Exhibition(
        title=parsed.title,
        theme=parsed.theme,
        narrative=parsed.narrative,
        stops=parsed.stops,
        provider=provider or None,
        created_by=user_id,
    )
    session.add(exhibition)
    await session.flush()

    for index, stop in enumerate(parsed.stops):
        session.add(
            ExhibitionStop(
                exhibition_id=exhibition.id,
                item_id=stop["item_id"],
                order_index=index,
                title=stop.get("title"),
                caption=stop.get("caption"),
            )
        )

    await session.commit()
    await session.refresh(exhibition)
    return exhibition


# ---------------------------------------------------------------------------
# 学者档案
# ---------------------------------------------------------------------------

# 学人档案的 content 每行是一篇论文：`题名 | 期刊 | 年份`。
# 分隔符不统一（有全角竖线、有多余空格），所以两种都认。
_PAPER_SPLIT = re.compile(r"\s*[|｜]\s*")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def parse_papers(content: str | None) -> list[dict[str, str]]:
    """把学人档案的正文解析成论文列表。

    这一层刻意做得**宽容**：解析不出期刊或年份的行仍然保留题名 ——
    丢掉一行等于凭空少了一篇论文，而少一个字段比少一篇论文好得多。
    """
    papers: list[dict[str, str]] = []
    for line in (content or "").splitlines():
        text = line.strip()
        if not text:
            continue
        parts = [part.strip() for part in _PAPER_SPLIT.split(text)]
        title = parts[0] if parts else ""
        if not title:
            continue
        venue = parts[1] if len(parts) > 1 else ""
        year = ""
        if len(parts) > 2 and parts[2]:
            found = _YEAR_RE.search(parts[2])
            year = found.group(0) if found else parts[2]
        if not year:
            found = _YEAR_RE.search(text)
            year = found.group(0) if found else ""
        papers.append({"title": title, "venue": venue, "year": year})
    return papers


def _top_counts(values: list[str], limit: int) -> list[dict]:
    """按出现次数降序统计；同次数按名称排序，保证结果稳定可复现。"""
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = counts.get(value, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"name": name, "count": count} for name, count in ordered[:limit]]


async def scholar_profile(session: AsyncSession, item_id: int, *, peer_limit: int = 12) -> dict | None:
    """学者的完整档案：论文、期刊、年份分布、机构，以及同机构的其他学人。

    找不到条目返回 None（路由层转 404），不抛异常。
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None:
        return None

    papers = parse_papers(item.content)
    years = [p["year"] for p in papers if p["year"]]

    relations = (
        (
            await session.execute(
                select(KnowledgeTriple)
                .where(KnowledgeTriple.item_id == item_id)
                .order_by(KnowledgeTriple.predicate, KnowledgeTriple.object)
            )
        )
        .scalars()
        .all()
    )

    org_relations = [
        {
            "name": triple.object,
            "predicate": triple.predicate,
            "evidence": triple.source_span,
        }
        for triple in relations
        if (triple.object_type or "") == "org"
    ]
    org_names = [org["name"] for org in org_relations]

    # 同机构学人：与本人共享任一机构、且本身也是学人档案的其他条目。
    # 这是数据里**真实存在**的关系（`任职于` 三元组），不是推测出来的「合作者」。
    peers: list[dict] = []
    if org_names:
        peer_rows = (
            await session.execute(
                select(
                    SpecialCollectionItem.id,
                    SpecialCollectionItem.title,
                    func.count(func.distinct(KnowledgeTriple.object)),
                )
                .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
                .where(
                    KnowledgeTriple.predicate == "任职于",
                    KnowledgeTriple.object.in_(org_names),
                    KnowledgeTriple.item_id != item_id,
                    SpecialCollectionItem.collection_type == "hongshu",
                )
                .group_by(SpecialCollectionItem.id)
                .order_by(func.count(func.distinct(KnowledgeTriple.object)).desc())
                .limit(peer_limit)
            )
        ).all()
        peers = [{"item_id": row[0], "name": row[1], "shared_orgs": row[2]} for row in peer_rows]

    return {
        "item_id": item.id,
        "title": item.title,
        "creator": item.creator,
        "era": item.era,
        "carrier": item.carrier,
        "language": item.language,
        "description": item.description,
        "source_url": item.source_url,
        "is_vectorized": bool(item.is_vectorized),
        "paper_count": len(papers),
        "papers": papers,
        "year_min": min(years) if years else "",
        "year_max": max(years) if years else "",
        "year_distribution": _top_counts(years, 40),
        "venues": _top_counts([p["venue"] for p in papers], 12),
        "orgs": _top_counts([org["name"] for org in org_relations], 12),
        "peers": peers,
        # 字段必须与 TripleOut 完全对齐：那里 id 是必填的，
        # 少一个键就抛 ResponseValidationError（HTTP 500），而且**只有带真实数据
        # 请求时才会暴露** —— 单元测试与 schema 键检查都发现不了。
        "relations": [
            {
                "id": triple.id,
                "subject": triple.subject,
                "predicate": triple.predicate,
                "object": triple.object,
                "subject_type": triple.subject_type,
                "object_type": triple.object_type,
                "confidence": triple.confidence,
                "source_span": triple.source_span,
                "item_id": triple.item_id,
            }
            for triple in relations
        ],
    }

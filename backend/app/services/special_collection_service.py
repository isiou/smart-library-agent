"""特藏语义检索、知识图谱抽取与 AI 辅助虚拟策展。"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import Text, cast, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Exhibition,
    ExhibitionStop,
    KnowledgeEntityAlias,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.prompts.special_prompt import CURATION_SYSTEM, build_triple_system
from app.services.document_service import generate_text
from app.services.graph_alignment import EntityResolver, canonical_kind, normalize_entity_name
from app.services.rag_service import RAGService
from app.utils.executors import run_llm, run_rag
from app.utils.json_extract import extract_json_array, extract_json_object
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)

SPECIAL_COLLECTION_CHROMA = "special_collections"
# 批量索引时正文截断长度，保留研究方向可检索性并降低嵌入成本。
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

# 学人档案导入幂等键前缀，仅此前缀条目按学人档案处理，避免把文章段落当论文。
SCHOLAR_SOURCE_PREFIX = "libdata:scholar:"


def is_scholar_source(source_url: str | None) -> bool:
    """来源是否为开放数据导入的学人档案。"""
    return (source_url or "").startswith(SCHOLAR_SOURCE_PREFIX)


def public_source_url(value: str | None) -> str | None:
    """把内部来源标记还原成可公开访问的链接。"""
    text = str(value or "").strip()
    if text.startswith("demo:wikidata:"):
        qid = text.rsplit(":", 1)[-1]
        return f"https://www.wikidata.org/wiki/{qid}" if qid else None
    if text.startswith(("http://", "https://")):
        return text
    return None


ENTITY_TYPES = ("person", "place", "org", "work", "event", "time", "concept")

# 文献类型与 Wikidata P31 类型标签不是主题词，排除出关键词云。
_GENERIC_KEYWORDS = {
    "article",
    "review",
    "proceedings paper",
    "editorial material",
    "letter",
    "meeting abstract",
    "article in press",
    "article; early access",
    "journal article (ja)",
    "conference article (ca)",
    "review article",
    "early access",
    "unknown",
    # Wikidata 的 P31 类型标签：它们是「这是什么」，不是主题词。
    "文化遺產",
    "文化遗产",
    "人類",
    "人类",
    "区（市辖区）",
    "文物保护单位",
    "地级市",
    "大城市",
    "国家5a级旅游景区",
    "教育机构",
    "教育機構",
    "島嶼",
    "岛屿",
    "大學",
    "大学",
    "博物館",
    "博物馆",
    "佛寺",
    "港口",
    "鐵路車站",
    "铁路车站",
    "高等教育机构",
    "高等教育機構",
    "音乐类型",
    "歌劇體裁",
    "歌剧体裁",
    "電影",
    "电影",
    "组织",
    "機構",
    "机构",
    "地点",
    "人物",
}


@dataclass
class Triple:
    """一条知识三元组及其类型、置信度与原文依据。"""

    subject: str
    predicate: str
    object: str
    subject_type: str = "concept"
    object_type: str = "concept"
    confidence: str = "medium"
    source_span: str = ""


# 索引


def build_item_text(item: SpecialCollectionItem, *, max_content_chars: int | None = None) -> str:
    """构造特藏条目的嵌入文本，元数据前置以主导向量。

    Args:
        item: 特藏条目。
        max_content_chars: 正文截断长度，None 表示不截断。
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


def index_item(item: SpecialCollectionItem, *, chunked: bool | None = None) -> int:
    """（重新）索引单个特藏条目。

    Args:
        item: 特藏条目。
        chunked: 是否分块；None 时学人档案用单向量加截断，其余类型分块不截断。

    Returns:
        写入的向量数。
    """
    if chunked is None:
        chunked = item.collection_type != TYPE_HONGSHU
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
    include_archived: bool = False,
    batch_size: int = 200,
    progress=None,
) -> dict:
    """批量建立特藏条目的向量索引。

    Args:
        session: 异步数据库会话。
        limit: 最多处理的条目数，None 表示不限。
        force: 为 True 时重建已有索引的条目。
        include_archived: 是否纳入归档条目，仅"重建全部"清空集合后需要。
        batch_size: 每批读取的条目数。
        progress: 进度回调，接收 (已完成, 总数)。

    Returns:
        含 total/indexed/skipped/errors/vectors 的统计字典。
    """
    from sqlalchemy import select as _select

    id_stmt = _select(SpecialCollectionItem.id).order_by(SpecialCollectionItem.id)
    if not include_archived:
        id_stmt = id_stmt.where(
            or_(
                SpecialCollectionItem.status.is_(None),
                SpecialCollectionItem.status != ARCHIVED_STATUS,
            )
        )
    if not force:
        id_stmt = id_stmt.where(SpecialCollectionItem.is_vectorized.is_not(True))
    if limit:
        id_stmt = id_stmt.limit(limit)

    # 先取 id 再按批取整行，避免一次性把全部正文读进内存。
    item_ids = list((await session.execute(id_stmt)).scalars().all())
    total = len(item_ids)
    stats = {"total": total, "indexed": 0, "skipped": 0, "errors": 0, "vectors": 0}

    if not total:
        return stats

    for batch_start in range(0, total, batch_size):
        batch_ids = item_ids[batch_start : batch_start + batch_size]
        batch_items = (
            (
                await session.execute(
                    _select(SpecialCollectionItem).where(SpecialCollectionItem.id.in_(batch_ids))
                )
            )
            .scalars()
            .all()
        )
        # 结束批量读取的读事务；否则本批所有嵌入都跨在同一快照上。
        await session.commit()
        for item in batch_items:
            if session.in_transaction():
                await session.commit()
            done = stats["indexed"] + stats["skipped"] + stats["errors"] + 1
            try:
                written = await run_rag(index_item, item)
            except Exception as exc:
                # 单条出错不能中断上万行的重建。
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

            if progress is not None:
                progress(done, total)

        await session.commit()

    return stats


def retrieve_special(
    query: str,
    *,
    top_k: int = 5,
    collection_type: str | None = None,
) -> list[dict]:
    """只在特藏范围内做语义检索，调用方须再用 `filter_active_hits()` 过滤。"""
    from app.services.rag_service import RAGService

    where = {"category": collection_type} if collection_type in COLLECTION_TYPES else None
    # 分块条目可能让同一个 item 出现多次；先多取一些，再按 item 去重。
    raw_hits = RAGService.query_collection(
        SPECIAL_COLLECTION_CHROMA,
        query,
        min(max(top_k * 2, top_k), 50),
        where=where,
    )
    best: dict[str, dict] = {}
    for position, (doc, meta, score) in enumerate(raw_hits):
        raw_id = meta.get("entry_id")
        item_id = "" if raw_id is None else str(raw_id)
        # 0 是合法 id 不能当缺失；缺 id 的行给一个仅用于本次去重的键。
        dedupe_key = item_id or f"__missing_{position}"
        hit = {
            "item_id": item_id,
            "title": meta.get("title") or "",
            "collection_type": COLLECTION_TYPES.get(
                meta.get("category", TYPE_OTHER), meta.get("category", "")
            ),
            "snippet": (doc or "")[:300],
            "score": score,
        }
        previous = best.get(dedupe_key)
        if previous is None or (score or 0) > (previous.get("score") or 0):
            best[dedupe_key] = hit
    return sorted(best.values(), key=lambda hit: hit.get("score") or 0, reverse=True)[:top_k]


def _coerce_item_id(value) -> int | None:
    """把命中元数据里的条目编号转成整型，失败返回 None。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def filter_active_hits(session: AsyncSession, hits: list[dict]) -> list[dict]:
    """筛掉归档、缺失于 SQLite 以及尚未重建索引的向量命中。"""
    ids = {item_id for hit in hits if (item_id := _coerce_item_id(hit.get("item_id")))}
    if not ids:
        return []
    active = set(
        (
            await session.execute(
                select(SpecialCollectionItem.id).where(
                    SpecialCollectionItem.id.in_(ids),
                    SpecialCollectionItem.is_vectorized.is_(True),
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != ARCHIVED_STATUS,
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        hit
        for hit in hits
        if (item_id := _coerce_item_id(hit.get("item_id"))) is not None and item_id in active
    ]


# 知识图谱：抽取

# 谓词归一化表，只作用于 LLM 抽取路径；开放数据导入的三元组不改写。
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
    """把自由填写的谓词映射到规范词表，只作用于 LLM 抽取路径。"""
    text = (predicate or "").strip()
    if not text:
        return ""
    if text in PREDICATE_ALIASES:
        return PREDICATE_ALIASES[text]
    # 去掉「为」「是」等尾部衬词后再查一次：「年份为」→「年份」。
    stripped = text.rstrip("为的是")
    return PREDICATE_ALIASES.get(stripped, text)


def _parse_triples(raw: str) -> list[Triple] | None:
    """解析模型的 JSON，容忍代码围栏与多余散文；无法解析返回 None。"""
    try:
        data = extract_json_array(raw or "")
    except ValueError:
        return None

    out: list[Triple] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        subject = str(entry.get("subject") or "").strip()
        # 必须在空值检查之前归一化：别名可能映射成 ""，那属于畸形输入。
        predicate = normalize_predicate(str(entry.get("predicate") or ""))
        obj = str(entry.get("object") or "").strip()
        if not (subject and predicate and obj):
            continue
        if len(subject) > 200 or len(predicate) > 80 or len(obj) > 200:
            continue
        st = canonical_kind(entry.get("subject_type"))
        ot = canonical_kind(entry.get("object_type"))
        out.append(
            Triple(
                subject=subject,
                predicate=predicate,
                object=obj,
                subject_type=st,
                object_type=ot,
                confidence=str(entry.get("confidence") or "medium").strip().lower()[:10],
                source_span=str(entry.get("evidence") or "").strip()[:1000],
            )
        )
    return out


def _normalize_evidence(text: str) -> str:
    """压掉全部空白，供依据逐字匹配。"""
    return "".join(str(text or "").split())


def _verified_triples(triples: list[Triple], body: str) -> list[Triple]:
    """只保留依据能逐字在原文中找到的边。"""
    normalized_body = _normalize_evidence(body)
    verified: list[Triple] = []
    for triple in triples:
        evidence = _normalize_evidence(triple.source_span)
        if not evidence:
            logger.warning("Dropped triple without evidence: %s %s", triple.subject, triple.predicate)
            continue
        if evidence not in normalized_body:
            logger.warning("Dropped triple with non-verbatim evidence: %s", evidence[:80])
            continue
        verified.append(triple)
    return verified


def extract_triples_for_item(item: SpecialCollectionItem, *, provider: str = "") -> list[Triple] | None:
    """对单个条目做关系抽取（同步阻塞）；解析失败返回 None。"""
    body = build_item_text(item)
    if len(body.strip()) < 20:
        return []
    raw = generate_text(build_triple_system(ENTITY_TYPES), body, provider=provider, temperature=0.1)
    parsed = _parse_triples(raw)
    if parsed is None:
        return None
    return _verified_triples(parsed, body)


def _item_institutions(item: SpecialCollectionItem) -> list[str]:
    """从学人档案关键词里取机构名列表。"""
    keywords = item.keywords
    if isinstance(keywords, str):
        try:
            keywords = json.loads(keywords)
        except (TypeError, ValueError):
            return []
    if not isinstance(keywords, dict):
        return []
    values = keywords.get("institutions") or []
    if not isinstance(values, list):
        return []
    return [str(value).strip() for value in values if str(value).strip()]


def build_scholar_triples_from_item(item: SpecialCollectionItem) -> list[Triple]:
    """按学人档案的结构化字段确定性重建关系，不调用模型。"""
    creator = (item.creator or item.title or "").strip()
    if not creator:
        return []
    triples: list[Triple] = []
    seen: set[tuple[str, str, str]] = set()

    def add(subject: str, predicate: str, obj: str, st: str, ot: str, evidence: str) -> None:
        key = (subject, predicate, obj)
        if not subject or not obj or key in seen:
            return
        seen.add(key)
        triples.append(
            Triple(
                subject=subject,
                predicate=predicate,
                object=obj,
                subject_type=st,
                object_type=ot,
                confidence="high",
                source_span=evidence,
            )
        )

    for institution in _item_institutions(item):
        add(creator, "任职于", institution, "person", "org", f"作者单位字段 → {institution}")
    for paper in parse_papers(item.content):
        title = paper["title"]
        if not title:
            continue
        add(creator, "发表", title, "person", "work", f"论文题名：{title}")
        if paper["venue"]:
            add(title, "刊载于", paper["venue"], "work", "work", f"期刊名称字段 → {paper['venue']}")
        if paper["year"]:
            add(title, "发表日期", paper["year"], "work", "time", f"发表日期字段 → {paper['year']}")
    return triples


async def rebuild_graph_for_item(
    session: AsyncSession,
    item: SpecialCollectionItem,
    *,
    provider: str = "",
) -> int:
    """替换条目的三元组并返回入库条数；学人档案走确定性规则。"""
    if is_scholar_source(item.source_url):
        triples = build_scholar_triples_from_item(item)
    else:
        triples = await run_llm(extract_triples_for_item, item, provider=provider, timeout=120)
        if triples is None:
            raise ValueError("模型输出无法解析，已保留原有关系。")

    try:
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
    except Exception:
        # 删除与写入必须一起回滚；否则模型解析成功但入库失败时旧图谱被清空。
        await session.rollback()
        raise
    logger.info("Item %s: %d triples", item.id, len(triples))
    return len(triples)


ARCHIVED_STATUS = "archived"

_KIND_RANK = {
    "person": 6,
    "org": 5,
    "work": 4,
    "event": 3,
    "place": 2,
    "time": 1,
    "keyword": 1,
    "concept": 0,
}

_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

# 中英术语对照，供中文主题匹配英文论文题名与期刊。
CURATION_TERM_ALIASES = {
    "红树林": "mangrove",
    "红树": "mangrove",
    "海岸": "coastal",
    "湿地": "wetland",
    "海洋": "marine",
    "生态": "ecolog",
    "河口": "estuar",
    "潮间带": "intertidal",
    "渔业": "fisher",
    "水产": "aquacultur",
    "蓝碳": "blue carbon",
}


def flatten_keywords(value) -> list[str]:
    """把条目的两种关键词形状摊平成字符串列表，剔除元数据字段。"""
    out: list[str] = []

    def walk(node) -> None:
        if isinstance(node, str):
            word = node.strip()
            # 原生 SQL 取出的 JSON 列是字符串，先解析再摊平。
            if word.startswith(("[", "{")):
                try:
                    walk(json.loads(word))
                    return
                except (ValueError, TypeError):
                    pass
            if word and len(word) <= 80 and not word.isdigit():
                out.append(word)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for key, item in node.items():
                if str(key) in {"paper_count", "source"}:
                    continue
                walk(item)

    walk(value)
    # dict.fromkeys 保序去重，避免同一个词在关键词云里出现三次。
    return list(dict.fromkeys(out))


async def _load_resolver(session: AsyncSession) -> EntityResolver:
    """加载实体别名解析器。"""
    rows = (await session.execute(select(KnowledgeEntityAlias.alias, KnowledgeEntityAlias.canonical))).all()
    return EntityResolver(dict(rows))


async def entity_suggestions(session: AsyncSession, query: str, *, limit: int = 10) -> list[dict]:
    """按关联度给出实体候选，LIKE 下推 SQL 并做别名合并。"""
    value = (query or "").strip()
    if not value:
        return []
    pattern = like_pattern(value)
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    no_self_loop = KnowledgeTriple.subject != KnowledgeTriple.object
    subject_rows = (
        await session.execute(
            select(KnowledgeTriple.subject.label("name"), func.count(KnowledgeTriple.id).label("n"))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(KnowledgeTriple.subject.ilike(pattern, escape="\\"), active, no_self_loop)
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(limit * 3)
        )
    ).all()
    object_rows = (
        await session.execute(
            select(KnowledgeTriple.object.label("name"), func.count(KnowledgeTriple.id).label("n"))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(KnowledgeTriple.object.ilike(pattern, escape="\\"), active, no_self_loop)
            .group_by(KnowledgeTriple.object)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(limit * 3)
        )
    ).all()

    resolver = await _load_resolver(session)
    counts: dict[str, int] = {}
    display: dict[str, str] = {}
    for name, count in [*subject_rows, *object_rows]:
        canonical = resolver.canonical(name)
        counts[canonical] = counts.get(canonical, 0) + int(count or 0)
        display.setdefault(canonical, resolver.display(name))

    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[: limit * 3]
    return [{"name": display[name], "count": count} for name, count in ordered[:limit]]


async def _resolve_subject(session: AsyncSession, resolver: EntityResolver, subject: str) -> tuple[str, bool]:
    """把用户输入解析到库里的实体名，精确不中时退回最相关候选并标记 fuzzy。"""
    variants = resolver.variants(subject)
    if not variants:
        return subject, False
    matched = (
        await session.execute(
            select(func.count(KnowledgeTriple.id))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(
                or_(
                    SpecialCollectionItem.status.is_(None),
                    SpecialCollectionItem.status != ARCHIVED_STATUS,
                ),
                or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants)),
                KnowledgeTriple.subject != KnowledgeTriple.object,
            )
        )
    ).scalar() or 0
    if matched:
        return resolver.display(subject), False

    candidates = await entity_suggestions(session, subject, limit=5)
    if not candidates:
        return resolver.display(subject), False
    # 前缀命中取最短实体名，更一般的实体更可能是目标。
    value = subject.strip()
    prefix_hits = [row for row in candidates if row["name"].startswith(value)]
    if prefix_hits:
        chosen = min(prefix_hits, key=lambda row: (len(row["name"]), -row["count"]))
        return chosen["name"], True
    return candidates[0]["name"], True


async def _active_entity_exists(
    session: AsyncSession,
    resolver: EntityResolver,
    name: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> bool:
    """判断名字是否在当前筛选范围的活跃三元组里作为实体出现。"""
    variants = resolver.variants(name)
    if not variants:
        return False
    conditions = [
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
        or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants)),
        KnowledgeTriple.subject != KnowledgeTriple.object,
    ]
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if item_id is not None:
        conditions.append(KnowledgeTriple.item_id == item_id)
    row = (
        await session.execute(
            select(KnowledgeTriple.id)
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(*conditions)
            .limit(1)
        )
    ).first()
    return row is not None


async def _items_by_keyword(
    session: AsyncSession,
    keyword: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> list[dict]:
    """关键词命中的条目：JSON 树文本值精确匹配，再并入子串命中。"""
    value = (keyword or "").strip()
    if not value:
        return []

    scope = ""
    scope_params: dict = {}
    if collection_type:
        scope += "\n          AND sci.collection_type = :collection_type"
        scope_params["collection_type"] = collection_type
    if item_id is not None:
        scope += "\n          AND sci.id = :item_id"
        scope_params["item_id"] = item_id

    base_sql = """
        SELECT DISTINCT sci.id, sci.title, sci.creator, sci.collection_type, sci.source_url, sci.keywords
        FROM special_collection_items sci, json_tree(sci.keywords) jt
        WHERE jt.type = 'text'
          AND COALESCE(sci.status, '') != :archived
          AND {condition}{scope}
        ORDER BY sci.id
        LIMIT 200
    """
    exact = (
        await session.execute(
            text(base_sql.format(condition="lower(trim(jt.value)) = lower(:value)", scope=scope)),
            {"value": value, "archived": ARCHIVED_STATUS, **scope_params},
        )
    ).all()
    # 精确命中后仍并入子串命中，覆盖「校主陈嘉庚」这类复合关键词。
    pattern = like_pattern(value)
    partial = (
        await session.execute(
            text(
                base_sql.format(
                    condition="lower(trim(jt.value)) LIKE lower(:pattern) ESCAPE '\\'",
                    scope=scope,
                )
            ),
            {"pattern": pattern, "archived": ARCHIVED_STATUS, **scope_params},
        )
    ).all()

    merged: dict[int, dict] = {}
    for row in [*exact, *partial]:
        merged.setdefault(
            row[0],
            {
                "id": row[0],
                "title": row[1],
                "creator": row[2],
                "collection_type": row[3],
                "source_url": row[4],
                "keywords": flatten_keywords(row[5]),
            },
        )
    return list(merged.values())


async def _entity_kind_overrides(
    session: AsyncSession, resolver: EntityResolver, names: list[str]
) -> dict[str, str]:
    """按实体在全部活跃资料里出现过的类型投票，取最具体的一个稳定身份。"""
    canonical_names = {resolver.canonical(name) for name in names if name}
    if not canonical_names:
        return {}

    variant_to_canonical: dict[str, str] = {}
    for canonical in canonical_names:
        for variant in resolver.variants(canonical):
            variant_to_canonical[variant] = canonical
    variants = list(variant_to_canonical)
    if not variants:
        return {}

    # SQLite 单条语句变量上限 999，变体按每批 400 分批查询。
    rows: list[tuple[str, str]] = []
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    for start in range(0, len(variants), 400):
        chunk = variants[start : start + 400]
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.subject, KnowledgeTriple.subject_type)
                    .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
                    .where(active, KnowledgeTriple.subject.in_(chunk))
                    .distinct()
                )
            ).all()
        )
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.object, KnowledgeTriple.object_type)
                    .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
                    .where(active, KnowledgeTriple.object.in_(chunk))
                    .distinct()
                )
            ).all()
        )

    best: dict[str, str] = {}
    for name, kind in rows:
        canonical = variant_to_canonical.get(name)
        if not canonical:
            continue
        kind = (kind or "concept").lower()
        if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(best.get(canonical, ""), -1):
            best[canonical] = kind
    return best


async def _items_mentioning(
    session: AsyncSession,
    resolver: EntityResolver,
    name: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> list[dict]:
    """取标题/责任者直接写着该实体的条目，供聚焦摘要使用。"""
    variants = resolver.variants(name)
    if not variants:
        return []
    conditions = [
        or_(
            SpecialCollectionItem.title.in_(variants),
            SpecialCollectionItem.creator.in_(variants),
        ),
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
    ]
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if item_id is not None:
        conditions.append(SpecialCollectionItem.id == item_id)
    rows = (
        await session.execute(
            select(
                SpecialCollectionItem.id,
                SpecialCollectionItem.title,
                SpecialCollectionItem.creator,
                SpecialCollectionItem.collection_type,
                SpecialCollectionItem.source_url,
                SpecialCollectionItem.keywords,
            ).where(*conditions)
        )
    ).all()
    return [
        {
            "id": row[0],
            "title": row[1],
            "creator": row[2],
            "collection_type": row[3],
            "source_url": row[4],
            "keywords": flatten_keywords(row[5]),
        }
        for row in rows
    ]


def _fuse_edges(
    triples,
    resolver: EntityResolver,
    kind_overrides: dict[str, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """把三元组变成对齐后的节点与融合后的边，同端点同谓词的边合并。"""
    best_kind: dict[str, str] = dict(kind_overrides or {})
    resolved_rows: list[tuple[str, str, str, str]] = []
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        if not source or not target:
            continue
        s_kind = (triple.subject_type or "concept").lower()
        o_kind = (triple.object_type or "concept").lower()
        if _KIND_RANK.get(s_kind, 0) > _KIND_RANK.get(best_kind.get(source, ""), -1):
            best_kind[source] = s_kind
        if _KIND_RANK.get(o_kind, 0) > _KIND_RANK.get(best_kind.get(target, ""), -1):
            best_kind[target] = o_kind
        resolved_rows.append((source, target, triple.predicate, triple.source_span or ""))

    edges_by_key: dict[tuple[str, str, str], dict] = {}
    for source, target, predicate, evidence in resolved_rows:
        key = (source, target, predicate)
        edge = edges_by_key.get(key)
        if edge is None:
            edge = {
                "source": f"{best_kind.get(source, 'concept')}:{source}",
                "target": f"{best_kind.get(target, 'concept')}:{target}",
                "label": predicate,
                "item_ids": [],
                "evidences": [],
                "count": 0,
                "confidence": "low",
                "_key": key,
            }
            edges_by_key[key] = edge
        elif edge["source"].split(":", 1)[0] != best_kind.get(source, "concept"):
            edge["source"] = f"{best_kind.get(source, 'concept')}:{source}"
        if edge["target"].split(":", 1)[0] != best_kind.get(target, "concept"):
            edge["target"] = f"{best_kind.get(target, 'concept')}:{target}"
        edge["count"] += 1
        if evidence and evidence not in edge["evidences"] and len(edge["evidences"]) < 5:
            edge["evidences"].append(evidence)

    # 置信度要按原始行单独累计，不能从上面那个分支里猜。
    confidence_by_key: dict[tuple[str, str, str], int] = {}
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        key = (source, target, triple.predicate)
        confidence_by_key[key] = max(
            confidence_by_key.get(key, 0),
            _CONFIDENCE_RANK.get((triple.confidence or "medium").lower(), 2),
        )

    # item_ids 也按原始行累计。
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        key = (source, target, triple.predicate)
        edge = edges_by_key.get(key)
        if edge is None:
            continue
        if triple.item_id is not None and triple.item_id not in edge["item_ids"]:
            edge["item_ids"].append(triple.item_id)

    edges = list(edges_by_key.values())
    for edge in edges:
        key = edge.pop("_key")
        edge["item_ids"].sort()
        edge["item_id"] = edge["item_ids"][0] if edge["item_ids"] else None
        edge["evidence"] = "\n".join(edge["evidences"])
        edge["confidence"] = {3: "high", 2: "medium", 1: "low"}.get(confidence_by_key.get(key, 2), "medium")

    degrees: Counter = Counter()
    for edge in edges:
        degrees[edge["source"]] += 1
        degrees[edge["target"]] += 1

    nodes: dict[str, dict] = {}
    for name, kind in best_kind.items():
        node_id = f"{kind}:{name}"
        nodes[node_id] = {
            "id": node_id,
            "label": name,
            "kind": kind,
            "degree": degrees.get(node_id, 0),
            "aliases": resolver.aliases_of(name),
        }
    return (
        sorted(nodes.values(), key=lambda n: n["degree"], reverse=True),
        edges,
    )


def _edge_between(edges: list[dict], source_id: str, target_id: str, label: str) -> dict | None:
    """查找指定端点与标签的边。"""
    for edge in edges:
        if edge["source"] == source_id and edge["target"] == target_id and edge["label"] == label:
            return edge
    return None


def _keyword_edges(
    keyword: str,
    items: list[dict],
    nodes: dict[str, dict],
    edges: list[dict],
    resolver: EntityResolver,
    kind_overrides: dict[str, str] | None = None,
) -> str:
    """为关键词画星形图：关键词指向各资料的主体实体。"""
    keyword_name = normalize_entity_name(keyword) or str(keyword).strip()
    node_id = f"keyword:{keyword_name}"
    nodes.setdefault(
        node_id,
        {
            "id": node_id,
            # `#` 只是关键词的视觉记号；同名实体由 `load_graph` 直接复用。
            "label": f"#{keyword_name}",
            "kind": "keyword",
            "degree": 0,
            "aliases": [],
        },
    )
    for item in items:
        creator = (item.get("creator") or "").strip()
        title = (item.get("title") or "").strip()
        if creator:
            subject_name = resolver.canonical(creator)
            subject_kind = (kind_overrides or {}).get(subject_name) or (
                "person" if item.get("collection_type") == TYPE_HONGSHU else "org"
            )
        elif title:
            subject_name = resolver.canonical(title)
            subject_kind = (kind_overrides or {}).get(subject_name, "concept")
        else:
            continue
        subject_id = f"{subject_kind}:{subject_name}"
        nodes.setdefault(
            subject_id,
            {
                "id": subject_id,
                "label": subject_name,
                "kind": subject_kind,
                "degree": 0,
                "aliases": resolver.aliases_of(subject_name),
            },
        )
        edge = _edge_between(edges, node_id, subject_id, "关联资料")
        if edge is None:
            edges.append(
                {
                    "source": node_id,
                    "target": subject_id,
                    "label": "关联资料",
                    "item_ids": [item["id"]],
                    "item_id": item["id"],
                    "evidences": [f"关键词：{keyword_name}"],
                    "evidence": f"关键词：{keyword_name}",
                    "count": 1,
                    "confidence": "high",
                }
            )
        else:
            if item["id"] not in edge["item_ids"]:
                edge["item_ids"].append(item["id"])
                edge["count"] += 1
    nodes[node_id]["degree"] = sum(
        1 for edge in edges if edge["source"] == node_id or edge["target"] == node_id
    )
    return node_id


async def _focus_summary(
    session: AsyncSession,
    resolver: EntityResolver,
    *,
    canonical: str,
    requested: str,
    node_id: str,
    items: list[dict],
    triple_count: int,
    truncated: bool,
    fuzzy: bool = False,
) -> dict:
    """汇总聚焦视图的关键词、类别与匹配状态。"""
    keyword_counts: Counter = Counter()
    category_counts: Counter = Counter()
    for item in items:
        for word in item.get("keywords") or []:
            keyword_counts[word] += 1
        category = item.get("collection_type") or TYPE_OTHER
        category_counts[category] += 1

    keyword_rows = sorted(keyword_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:24]
    return {
        "type": "keyword" if node_id.startswith("keyword:") else "entity",
        "requested": requested,
        "resolved": canonical,
        "node_id": node_id,
        "matched": bool(items) or triple_count > 0,
        "fuzzy": fuzzy,
        "triple_count": triple_count,
        "item_count": len(items),
        "truncated": truncated,
        "keywords": [{"name": name, "count": count} for name, count in keyword_rows],
        "categories": [
            {
                "type": key,
                "label": COLLECTION_TYPES.get(key, key),
                "count": count,
            }
            for key, count in sorted(category_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "aliases": resolver.aliases_of(canonical),
        "items": [
            {
                "id": item["id"],
                "title": item.get("title") or "",
                "creator": item.get("creator"),
                "collection_type": item.get("collection_type") or TYPE_OTHER,
                "collection_type_label": COLLECTION_TYPES.get(
                    item.get("collection_type") or TYPE_OTHER, "特藏"
                ),
                "is_scholar": is_scholar_source(item.get("source_url")),
            }
            for item in items[:20]
        ],
    }


async def load_graph(
    session: AsyncSession,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
    predicate: str | None = None,
    subject: str | None = None,
    keyword: str | None = None,
    limit: int = 300,
    fuse: bool = True,
) -> dict:
    """知识图谱可视化的邻接数据：筛选下推 SQL，做实体对齐与关系融合并返回聚焦摘要。"""
    resolver = await _load_resolver(session)

    focus_items: list[dict] = []
    focus_note = ""
    requested_subject = subject or ""
    fuzzy = False
    keyword_items: list[dict] = []

    if keyword:
        canonical_keyword = resolver.canonical(keyword)
        if await _active_entity_exists(
            session,
            resolver,
            canonical_keyword,
            collection_type=collection_type,
            item_id=item_id,
        ):
            # 同名关键词按实体聚焦，避免关键词视图边数少一个数量级。
            subject = canonical_keyword
            requested_subject = str(keyword)
            focus_note = "关键词对应已有实体，已显示该实体的完整关系"
            keyword = None
        else:
            keyword_items = await _items_by_keyword(
                session, keyword, collection_type=collection_type, item_id=item_id
            )
            if not keyword_items:
                focus_note = "没有资料使用这个关键词"

    if subject and not keyword:
        resolved, fuzzy = await _resolve_subject(session, resolver, subject)
        subject = resolved
        focus_items = await _items_mentioning(
            session, resolver, resolved, collection_type=collection_type, item_id=item_id
        )

    conditions = [
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
        # 自环是抽取噪声，图与统计口径一起排除。
        KnowledgeTriple.subject != KnowledgeTriple.object,
    ]
    if item_id is not None:
        conditions.append(KnowledgeTriple.item_id == item_id)
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if predicate:
        conditions.append(KnowledgeTriple.predicate == predicate)

    if keyword:
        matched_ids = [item["id"] for item in keyword_items]
        if matched_ids:
            conditions.append(KnowledgeTriple.item_id.in_(matched_ids))
        else:
            conditions.append(KnowledgeTriple.id == -1)
    elif subject:
        variants = resolver.variants(subject)
        if variants:
            conditions.append(
                or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants))
            )
        else:
            conditions.append(KnowledgeTriple.id == -1)

    # 无筛选时与 `graph_stats` 同口径，复用其索引计数快路径。
    unfiltered = len(conditions) == 2
    if unfiltered:
        # 无筛选 COUNT 用 `item_id IN (活跃条目)` 命中索引。
        active_ids = select(SpecialCollectionItem.id).where(conditions[0])
        total = (
            await session.execute(
                select(func.count(KnowledgeTriple.id)).where(
                    KnowledgeTriple.item_id.in_(active_ids), conditions[1]
                )
            )
        ).scalar() or 0
    else:
        base = (
            select(KnowledgeTriple.id)
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(*conditions)
        )
        total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0

    query = (
        select(KnowledgeTriple)
        .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
        .where(*conditions)
        .order_by(KnowledgeTriple.id)
        .limit(limit)
    )
    triples = (await session.execute(query)).scalars().all()

    if subject:
        related_ids = {row.item_id for row in triples if row.item_id is not None}
        related_ids |= {item["id"] for item in focus_items}
        if related_ids:
            item_conditions = [SpecialCollectionItem.id.in_(related_ids)]
            if collection_type:
                item_conditions.append(SpecialCollectionItem.collection_type == collection_type)
            if item_id is not None:
                item_conditions.append(SpecialCollectionItem.id == item_id)
            rows = (
                await session.execute(
                    select(
                        SpecialCollectionItem.id,
                        SpecialCollectionItem.title,
                        SpecialCollectionItem.creator,
                        SpecialCollectionItem.collection_type,
                        SpecialCollectionItem.source_url,
                        SpecialCollectionItem.keywords,
                    ).where(*item_conditions)
                )
            ).all()
            focus_items = [
                {
                    "id": row[0],
                    "title": row[1],
                    "creator": row[2],
                    "collection_type": row[3],
                    "source_url": row[4],
                    "keywords": flatten_keywords(row[5]),
                }
                for row in rows
            ]
    elif keyword:
        focus_items = keyword_items

    kind_overrides = await _entity_kind_overrides(
        session,
        resolver,
        [
            *(row.subject for row in triples),
            *(row.object for row in triples),
            *((item.get("creator") or "") for item in keyword_items),
            *((item.get("title") or "") for item in keyword_items),
        ],
    )

    if fuse:
        nodes, edges = _fuse_edges(triples, resolver, kind_overrides)
    else:
        best_kind: dict[str, str] = dict(kind_overrides)
        resolved_rows = []
        for triple in triples:
            source = resolver.canonical(triple.subject)
            target = resolver.canonical(triple.object)
            for name, kind in (
                (source, (triple.subject_type or "concept").lower()),
                (target, (triple.object_type or "concept").lower()),
            ):
                if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(best_kind.get(name, ""), -1):
                    best_kind[name] = kind
            resolved_rows.append((source, target, triple.predicate, triple))
        node_map = {
            f"{kind}:{name}": {
                "id": f"{kind}:{name}",
                "label": name,
                "kind": kind,
                "degree": 0,
                "aliases": resolver.aliases_of(name),
            }
            for name, kind in best_kind.items()
        }
        edges = []
        for source, target, label, triple in resolved_rows:
            source_id = f"{best_kind.get(source, 'concept')}:{source}"
            target_id = f"{best_kind.get(target, 'concept')}:{target}"
            node_map[source_id]["degree"] += 1
            node_map[target_id]["degree"] += 1
            edges.append(
                {
                    "source": source_id,
                    "target": target_id,
                    "label": label,
                    "item_id": triple.item_id,
                    "item_ids": [triple.item_id] if triple.item_id is not None else [],
                    "confidence": triple.confidence,
                    "evidence": triple.source_span,
                    "evidences": [triple.source_span] if triple.source_span else [],
                    "count": 1,
                }
            )
        nodes = sorted(node_map.values(), key=lambda n: n["degree"], reverse=True)

    # 此处关键词已确认不是活跃实体，不会与实体节点重复。
    if keyword:
        node_map = {node["id"]: node for node in nodes}
        keyword_node_id = _keyword_edges(keyword, keyword_items, node_map, edges, resolver, kind_overrides)
        nodes = sorted(node_map.values(), key=lambda n: n["degree"], reverse=True)
        focus = await _focus_summary(
            session,
            resolver,
            canonical=normalize_entity_name(keyword),
            requested=str(keyword),
            node_id=keyword_node_id,
            items=focus_items,
            triple_count=len(triples),
            truncated=total > len(triples),
        )
        focus["note"] = focus_note
        # 摘要与画布必须显示同一个关系数：关键词模式还多一条「关联资料」合成边。
        focus["edge_count"] = len(edges)
    elif subject:
        canonical = resolver.canonical(subject)
        node_id = next(
            (
                node["id"]
                for node in nodes
                if node["label"] == normalize_entity_name(canonical) and node["kind"] != "keyword"
            ),
            f"concept:{normalize_entity_name(canonical)}",
        )
        if not any(node["id"] == node_id for node in nodes):
            nodes.append(
                {
                    "id": node_id,
                    "label": normalize_entity_name(canonical),
                    "kind": "concept",
                    "degree": 0,
                    "aliases": resolver.aliases_of(canonical),
                }
            )
        focus = await _focus_summary(
            session,
            resolver,
            canonical=normalize_entity_name(canonical),
            requested=requested_subject,
            node_id=node_id,
            items=focus_items,
            triple_count=len(triples),
            truncated=total > len(triples),
            fuzzy=fuzzy,
        )
        if focus_note:
            focus["note"] = focus_note
        focus["edge_count"] = len(edges)
    else:
        focus = None

    return {
        "nodes": nodes,
        "edges": edges,
        "triple_count": len(triples),
        "edge_count": len(edges),
        "fused": fuse,
        "truncated": total > len(triples),
        "focus": focus,
    }


async def graph_stats(session: AsyncSession) -> dict:
    """图谱页头统计：总量、类别、热门学者、谓词与关键词云。"""
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    total_items = (
        await session.execute(select(func.count(SpecialCollectionItem.id)).where(active))
    ).scalar() or 0
    archived_items = (
        await session.execute(
            select(func.count(SpecialCollectionItem.id)).where(
                SpecialCollectionItem.status == ARCHIVED_STATUS
            )
        )
    ).scalar() or 0
    # 用 `item_id IN (活跃条目)` 命中索引，避免 JOIN 全表扫描。
    active_ids = select(SpecialCollectionItem.id).where(active)
    # 图谱不画自环（见 `load_graph`），页头统计不能把自环算进去。
    no_self_loop = KnowledgeTriple.subject != KnowledgeTriple.object
    total_triples = (
        await session.execute(
            select(func.count(KnowledgeTriple.id)).where(
                KnowledgeTriple.item_id.in_(active_ids), no_self_loop
            )
        )
    ).scalar() or 0

    by_type = (
        await session.execute(
            select(
                SpecialCollectionItem.collection_type,
                func.count(SpecialCollectionItem.id),
            )
            .where(active)
            .group_by(SpecialCollectionItem.collection_type)
        )
    ).all()

    # 热门学者只统计 subject_type=person，排除论文题名。
    subject_rows = (
        await session.execute(
            select(KnowledgeTriple.subject, func.count(KnowledgeTriple.id).label("n"))
            .where(
                KnowledgeTriple.subject_type == "person",
                KnowledgeTriple.item_id.in_(active_ids),
            )
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(100)
        )
    ).all()
    resolver = await _load_resolver(session)
    subject_counts: Counter = Counter()
    subject_display: dict[str, str] = {}
    for name, count in subject_rows:
        canonical = resolver.canonical(name)
        subject_counts[canonical] += count
        subject_display.setdefault(canonical, resolver.display(name))
    top_subjects = [
        (subject_display[name], count)
        for name, count in sorted(subject_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    ]

    # 图谱界面要靠它提供有意义的筛选项：40 万条边，用户必须先按关系类型收窄才画得出来。
    by_predicate = (
        await session.execute(
            select(KnowledgeTriple.predicate, func.count(KnowledgeTriple.id).label("n"))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.predicate)
            .order_by(func.count(KnowledgeTriple.id).desc())
        )
    ).all()

    # 关键词云用 json_tree 摊平两种 JSON 形状，排除导入元数据。
    keyword_rows = (
        await session.execute(
            text(
                """
                SELECT jt.value AS keyword, COUNT(*) AS n
                FROM special_collection_items sci, json_tree(sci.keywords) jt
                WHERE jt.type = 'text'
                  AND COALESCE(sci.status, '') != :archived
                  AND jt.key NOT IN ('source', 'paper_count')
                  AND length(trim(jt.value)) BETWEEN 2 AND 40
                  AND trim(jt.value) NOT GLOB '*[0-9]*'
                GROUP BY jt.value
                ORDER BY n DESC, jt.value
                LIMIT 5000
                """
            ),
            {"archived": ARCHIVED_STATUS},
        )
    ).all()
    titles = set((await session.execute(select(SpecialCollectionItem.title).where(active))).scalars().all())
    # 实体关联度用 SQL 分组统计，作为关键词排序信号。
    entity_degree: Counter = Counter()
    for name, count in (
        await session.execute(
            select(KnowledgeTriple.subject, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.subject)
        )
    ).all():
        entity_degree[name] += count
    for name, count in (
        await session.execute(
            select(KnowledgeTriple.object, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.object)
        )
    ).all():
        entity_degree[name] += count

    keyword_rows = [
        (name, count) for name, count in keyword_rows if str(name).strip().lower() not in _GENERIC_KEYWORDS
    ]
    # 只为可能进入关键词云前排的实体查类型；全量 distinct 也是一种扫描。
    candidate_names = [name for name, _count in keyword_rows[:200]]
    entity_kind: dict[str, str] = {}
    if candidate_names:
        for name, kind in (
            await session.execute(
                select(KnowledgeTriple.subject, KnowledgeTriple.subject_type)
                .where(
                    KnowledgeTriple.item_id.in_(active_ids),
                    no_self_loop,
                    KnowledgeTriple.subject.in_(candidate_names),
                )
                .distinct()
            )
        ).all():
            kind = (kind or "concept").lower()
            if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(entity_kind.get(name, ""), -1):
                entity_kind[name] = kind
        for name, kind in (
            await session.execute(
                select(KnowledgeTriple.object, KnowledgeTriple.object_type)
                .where(
                    KnowledgeTriple.item_id.in_(active_ids),
                    no_self_loop,
                    KnowledgeTriple.object.in_(candidate_names),
                )
                .distinct()
            )
        ).all():
            kind = (kind or "concept").lower()
            if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(entity_kind.get(name, ""), -1):
                entity_kind[name] = kind
    # 优先展示含中文的主题词，出现在条目标题里的词加分。
    kind_bonus = {"person": 10, "org": 4, "work": 2, "event": 2}
    scored = [
        (
            name,
            count,
            count
            + (8 if name in titles else 0)
            + min(entity_degree.get(name, 0), 10)
            # 人物与机构加分，避免地点枢纽把人物挤到后面。
            + kind_bonus.get(entity_kind.get(name, ""), 0),
        )
        for name, count in keyword_rows
    ]
    chinese_rows = [row for row in scored if any("\u4e00" <= char <= "\u9fff" for char in str(row[0]))]
    if len(chinese_rows) >= 5:
        scored = chinese_rows
    scored.sort(key=lambda row: (-row[2], -row[1], row[0]))
    keyword_rows = [(name, count) for name, count, _score in scored[:30]]

    return {
        "items": total_items,
        "archived": archived_items,
        "triples": total_triples,
        # 未索引条数提示管理员显式建立向量索引。
        "indexed": (
            await session.execute(
                select(func.count())
                .select_from(SpecialCollectionItem)
                .where(SpecialCollectionItem.is_vectorized.is_(True), active)
            )
        ).scalar_one(),
        "by_type": [{"type": t, "label": COLLECTION_TYPES.get(t, t), "count": n} for t, n in by_type],
        "top_subjects": [{"name": s, "count": n} for s, n in top_subjects],
        "by_predicate": [{"predicate": p, "count": n} for p, n in by_predicate],
        "top_keywords": [{"name": name, "count": count} for name, count in keyword_rows],
    }


# 虚拟策展


@dataclass
class CurationResult:
    """AI 策展的结构化结果。"""

    title: str
    subtitle: str
    period: str
    theme: str
    narrative: str
    stops: list[dict]
    sections: list[dict]
    tags: list[str]
    graph_nodes: list[dict]
    layout: dict


def _render_catalogue(
    items: list[SpecialCollectionItem], relations: dict[int, list[str]] | None = None
) -> str:
    """把候选藏品渲染成给模型的目录文本。"""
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
        keywords = flatten_keywords(item.keywords)
        if keywords:
            bits.append("关键词：" + "、".join(keywords[:6]))
        if item.description:
            bits.append(f"提要：{item.description[:120]}")
        if relations and relations.get(item.id):
            bits.append("主要关系：" + "；".join(relations[item.id][:4]))
        lines.append("；".join(bits))
    return "\n".join(lines)


async def _curation_relations(
    session: AsyncSession, item_ids: list[int], *, per_item: int = 4
) -> dict[int, list[str]]:
    """给候选藏品补少量高价值关系，跳过发表类边。"""
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(KnowledgeTriple)
            .where(KnowledgeTriple.item_id.in_(item_ids))
            .order_by(KnowledgeTriple.id)
            .limit(400)
        )
    ).scalars()
    grouped: dict[int, list[str]] = {}
    for row in rows:
        bucket = grouped.setdefault(row.item_id, [])
        if len(bucket) >= per_item:
            continue
        if row.predicate in {"发表", "刊载于", "发表日期"}:
            continue
        bucket.append(f"{row.subject}—{row.predicate}→{row.object}")
    return grouped


async def _curation_candidates(
    session: AsyncSession,
    *,
    theme: str,
    description: str,
    collection_type: str | None,
    item_ids: list[int] | None,
    limit: int = 40,
) -> list[SpecialCollectionItem]:
    """按显式指定、结构化匹配、语义检索、补齐的顺序挑选候选藏品。"""
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    active_ids = set((await session.execute(select(SpecialCollectionItem.id).where(active))).scalars().all())
    ordered_ids: list[int] = []
    scores: dict[int, int] = {}

    def remember(value, score: int = 1) -> None:
        # Chroma 的 item_id 是字符串，统一转 int 并先过 SQLite 活跃集。
        try:
            item_value = int(value)
        except (TypeError, ValueError):
            return
        # 语义命中来自 Chroma，可能指向 archived/已删除条目；任何入口都先过 SQLite 活跃集。
        if item_value not in active_ids:
            return
        if item_value not in scores:
            ordered_ids.append(item_value)
        scores[item_value] = max(scores.get(item_value, 0), score)

    if item_ids:
        rows = (
            await session.execute(
                select(SpecialCollectionItem.id)
                .where(SpecialCollectionItem.id.in_(item_ids), active)
                .order_by(SpecialCollectionItem.id)
            )
        ).scalars()
        for value in rows:
            remember(value, score=1000)

    query_text = "；".join(part.strip() for part in (theme, description) if part and part.strip())
    if query_text:
        # 结构化匹配优先于语义检索，主题词更可靠。
        terms = [term for term in re.split(r"[\s，,。；;、与和及]+", query_text) if len(term) >= 2][:8]
        for chinese, english in CURATION_TERM_ALIASES.items():
            if chinese in query_text:
                terms.append(english)
        for term in list(dict.fromkeys(terms)):
            pattern = like_pattern(term)
            needle = term.lower()
            lowered_content = func.lower(SpecialCollectionItem.content)
            # 按命中次数排序后再截断，避免按 id 漏掉真正相关的条目。
            occurrences = func.length(lowered_content) - func.length(
                func.replace(lowered_content, needle, "")
            )
            term_rows = (
                await session.execute(
                    select(
                        SpecialCollectionItem.id,
                        SpecialCollectionItem.title,
                        SpecialCollectionItem.description,
                        SpecialCollectionItem.creator,
                        SpecialCollectionItem.content,
                    )
                    .where(
                        active,
                        or_(
                            SpecialCollectionItem.title.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.description.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.creator.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.content.ilike(pattern, escape="\\"),
                            cast(SpecialCollectionItem.keywords, Text).ilike(pattern, escape="\\"),
                        ),
                    )
                    .order_by(occurrences.desc(), SpecialCollectionItem.id)
                    .limit(80 if needle in {"mangrove", "红树", "红树林"} else 40)
                )
            ).all()
            # 主主题词权重高于泛化词，避免高产无关作者靠数量胜出。
            weight = (
                5
                if needle in {"mangrove", "红树", "红树林"}
                else (2 if needle in {"coastal", "wetland", "marine", "estuar", "intertidal"} else 1)
            )
            for row in term_rows:
                content = str(row[4] or "").lower()
                score = 0
                if needle in str(row[1] or "").lower():
                    score += 8
                if needle in str(row[2] or "").lower():
                    score += 4
                if needle in str(row[3] or "").lower():
                    score += 4
                # 命中次数加分，封顶 20。
                score += min(content.count(needle), 20)
                remember(row[0], score=score * weight)

        try:
            hits = await run_rag(retrieve_special, query_text, top_k=min(20, limit))
        except Exception as exc:
            logger.warning("Curation semantic retrieval unavailable: %s", exc)
            hits = []
        # 向量命中可能是 archived 或内容已变更但未重建索引的旧向量。
        hits = await filter_active_hits(session, hits)
        for hit in hits:
            remember(hit.get("item_id"), score=1)

    if len(ordered_ids) < 3:
        query = select(SpecialCollectionItem.id).where(active)
        if collection_type:
            query = query.where(SpecialCollectionItem.collection_type == collection_type)
        rows = (await session.execute(query.order_by(SpecialCollectionItem.id).limit(limit))).scalars()
        for value in rows:
            remember(value)

    # 结构化命中次数排序；显式传入的 item_ids 得分最高，保持在前。
    ordered_ids.sort(key=lambda item_id: (-scores.get(item_id, 0), item_id))

    ordered_ids = ordered_ids[:limit]
    if not ordered_ids:
        return []

    rows = (
        (
            await session.execute(
                select(SpecialCollectionItem).where(
                    SpecialCollectionItem.id.in_(ordered_ids),
                    SpecialCollectionItem.id.in_(active_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {item.id: item for item in rows}
    return [by_id[value] for value in ordered_ids if value in by_id]


def _sections_from_stops(stops: list[dict]) -> list[dict]:
    """由展项列表生成默认章节。"""
    if not stops:
        return []
    return [
        {
            "title": "展线",
            "description": "",
            # stop_orders 对外统一 1 基；内部 stop["order"] 是 0 基，不能直接透传。
            "stop_orders": list(range(1, len(stops) + 1)),
        }
    ]


def _parse_curation(
    raw: str,
    valid_ids: set[int],
    *,
    allowed_entities: set[str] | None = None,
    stop_count: int = 6,
) -> CurationResult | None:
    """解析模型策展 JSON，过滤编造的藏品编号，失败返回 None。"""
    try:
        data = extract_json_object(raw or "")
    except ValueError:
        # 解析不出就返回 None，调用方据此放弃这次策展结果。
        return None

    # 先把章节标题映射到下标，模型可以在 stop 里用章节名而不是数字。
    raw_sections = [section for section in (data.get("sections") or []) if isinstance(section, dict)]
    section_titles: dict[str, int] = {}
    for index, section in enumerate(raw_sections):
        title = str(section.get("title") or "").strip()
        if title:
            section_titles[title] = index

    stops: list[dict] = []
    for raw_stop in data.get("stops") or []:
        if not isinstance(raw_stop, dict):
            continue
        try:
            item_id = int(raw_stop.get("item_id"))
        except (TypeError, ValueError):
            continue
        # 挡住编造的 id：提示词已禁止虚构藏品，但模型仍可能失手。
        if item_id not in valid_ids:
            continue
        section_index = raw_stop.get("section_index")
        if section_index is None:
            section_index = section_titles.get(str(raw_stop.get("section") or "").strip(), 0)
        try:
            section_index = int(section_index)
        except (TypeError, ValueError):
            section_index = 0
        stops.append(
            {
                "item_id": item_id,
                "title": str(raw_stop.get("title") or "").strip()[:200],
                "caption": str(raw_stop.get("caption") or "").strip(),
                "section_index": max(section_index, 0),
            }
        )
    stops = stops[:stop_count]
    if not stops:
        return None

    if raw_sections:
        max_allowed = len(raw_sections) - 1
        for stop in stops:
            stop["section_index"] = min(stop["section_index"], max_allowed)
    max_section = max(stop["section_index"] for stop in stops)
    sections: list[dict] = []
    if raw_sections:
        for index in range(max_section + 1):
            raw_section = raw_sections[index] if index < len(raw_sections) else {}
            sections.append(
                {
                    "title": str(raw_section.get("title") or f"第 {index + 1} 章").strip()[:80],
                    "description": str(raw_section.get("description") or "").strip(),
                    "stop_orders": [
                        order for order, stop in enumerate(stops, 1) if stop["section_index"] == index
                    ],
                }
            )
    else:
        sections = _sections_from_stops(stops)

    tags = [
        str(tag).strip()[:30] for tag in (data.get("tags") or []) if isinstance(tag, str) and str(tag).strip()
    ][:10]

    graph_nodes: list[dict] = []
    for node in data.get("graph_nodes") or []:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        if not name:
            continue
        canonical = normalize_entity_name(name)
        if allowed_entities is not None and canonical not in allowed_entities:
            continue
        graph_nodes.append(
            {
                "name": name[:200],
                "kind": canonical_kind(node.get("kind")),
                "relation": str(node.get("relation") or "").strip()[:120],
            }
        )
    # 去重并按名称稳定排序：模型常把同一实体写两遍。
    graph_nodes = list({node["name"]: node for node in graph_nodes}.values())[:20]

    layout = data.get("layout") if isinstance(data.get("layout"), dict) else {}
    layout = {
        "style": str(layout.get("style") or "线性叙事").strip()[:40],
        "columns": max(1, min(int(layout.get("columns") or 1), 4))
        if str(layout.get("columns") or "1").isdigit()
        else 1,
        "notes": str(layout.get("notes") or "").strip()[:500],
    }

    return CurationResult(
        title=str(data.get("title") or "特藏专题展").strip()[:200],
        subtitle=str(data.get("subtitle") or "").strip()[:300],
        period=str(data.get("period") or "").strip()[:100],
        theme=str(data.get("theme") or "").strip()[:200],
        narrative=str(data.get("narrative") or "").strip(),
        stops=stops,
        sections=sections or _sections_from_stops(stops),
        tags=tags,
        graph_nodes=graph_nodes,
        layout=layout,
    )


async def _allowed_curation_entities(session: AsyncSession, item_ids: list[int]) -> set[str]:
    """收集候选资料里出现过的实体规范名。"""
    if not item_ids:
        return set()
    rows = (
        await session.execute(
            select(KnowledgeTriple.subject, KnowledgeTriple.object).where(
                KnowledgeTriple.item_id.in_(item_ids)
            )
        )
    ).all()
    return {normalize_entity_name(value) for row in rows for value in row if value}


async def generate_exhibition(
    session: AsyncSession,
    *,
    theme: str = "",
    description: str = "",
    collection_type: str | None = None,
    item_ids: list[int] | None = None,
    stop_count: int = 6,
    provider: str = "",
    user_id: int | None = None,
) -> Exhibition | None:
    """AI 辅助策展：按主题挑选藏品、组织展线，结果入草稿待审核。"""
    items = await _curation_candidates(
        session,
        theme=theme,
        description=description,
        collection_type=collection_type,
        item_ids=item_ids,
    )
    if not items:
        return None

    relations = await _curation_relations(session, [item.id for item in items])
    catalogue = _render_catalogue(items, relations)
    allowed_entities = await _allowed_curation_entities(session, [item.id for item in items])
    # 候选/关系/实体已取成纯数据或已加载；先把读事务收口，再等 LLM。
    await session.commit()
    brief = (
        f"策展主题：{theme.strip() or '（未指定，请从藏品中提炼）'}\n"
        f"策展说明：{description.strip() or '（未指定）'}\n"
        f"期望展项数：{max(3, min(stop_count, 12))}\n\n"
        f"藏品清单：\n{catalogue}"
    )

    raw = await run_llm(
        generate_text,
        CURATION_SYSTEM,
        brief,
        provider=provider,
        temperature=0.6,
        timeout=180,
    )
    parsed = _parse_curation(
        raw,
        {item.id for item in items},
        allowed_entities=allowed_entities,
        stop_count=max(3, min(stop_count, 12)),
    )
    if parsed is None:
        logger.warning("Curation output was not parseable")
        return None

    stops_json = [
        {
            "item_id": stop["item_id"],
            "title": stop.get("title"),
            "caption": stop.get("caption"),
            "order": order,
            "section_index": stop["section_index"],
        }
        for order, stop in enumerate(parsed.stops)
    ]
    exhibition = Exhibition(
        title=parsed.title,
        subtitle=parsed.subtitle or None,
        period=parsed.period or None,
        curator="图书馆特藏部",
        theme=parsed.theme,
        description=description.strip() or None,
        narrative=parsed.narrative,
        stops=stops_json,
        sections=parsed.sections,
        tags=parsed.tags,
        graph_nodes=parsed.graph_nodes,
        layout=parsed.layout,
        sources=[],
        status="draft",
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
                section_index=stop["section_index"],
                title=stop.get("title"),
                caption=stop.get("caption"),
            )
        )

    await session.commit()
    await session.refresh(exhibition)
    return exhibition


async def update_exhibition(
    session: AsyncSession,
    exhibition: Exhibition,
    *,
    updates: dict,
    stops: list[dict] | None = None,
) -> Exhibition:
    """更新策展元数据；传入 `stops` 时整体替换展项。"""
    allowed_scalar = {
        "title",
        "subtitle",
        "period",
        "curator",
        "theme",
        "description",
        "narrative",
        "tags",
        "sections",
        "graph_nodes",
        "layout",
        "sources",
    }
    for key, value in updates.items():
        if key in allowed_scalar:
            setattr(exhibition, key, value)

    if stops is not None:
        valid_ids = set(
            (
                await session.execute(
                    select(SpecialCollectionItem.id).where(
                        SpecialCollectionItem.id.in_([stop["item_id"] for stop in stops]),
                        or_(
                            SpecialCollectionItem.status.is_(None),
                            SpecialCollectionItem.status != ARCHIVED_STATUS,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        missing = [stop["item_id"] for stop in stops if stop["item_id"] not in valid_ids]
        if missing:
            raise ValueError(f"展项引用了不存在或已归档的藏品：{missing}")
        if not stops and (exhibition.status or "") == "published":
            raise ValueError("已发布展线不能清空展项")

        section_count = len(exhibition.sections or [])
        max_section = max(section_count - 1, 0)
        await session.execute(delete(ExhibitionStop).where(ExhibitionStop.exhibition_id == exhibition.id))
        normalized: list[dict] = []
        for order, stop in enumerate(stops):
            # section_index 超出章节数时夹到最后一章，避免展项在页面上无处可挂。
            section_index = min(max(int(stop.get("section_index") or 0), 0), max_section)
            session.add(
                ExhibitionStop(
                    exhibition_id=exhibition.id,
                    item_id=stop["item_id"],
                    order_index=order,
                    section_index=section_index,
                    title=stop.get("title"),
                    caption=stop.get("caption"),
                )
            )
            normalized.append(
                {
                    "item_id": stop["item_id"],
                    "title": stop.get("title"),
                    "caption": stop.get("caption"),
                    "order": order,
                    "section_index": section_index,
                }
            )
        exhibition.stops = normalized
        if exhibition.sections:
            # 展项顺序变化时同步重算各章节的 stop_orders。
            for section_index, section in enumerate(exhibition.sections):
                if isinstance(section, dict):
                    section["stop_orders"] = [
                        order
                        for order, stop in enumerate(normalized, 1)
                        if stop["section_index"] == section_index
                    ]
        else:
            exhibition.sections = _sections_from_stops(normalized)

    await session.commit()
    await session.refresh(exhibition)
    return exhibition


def set_exhibition_status(exhibition: Exhibition, status: str) -> None:
    """draft / published / archived 状态流转，空展线不能发布。"""
    if status not in {"draft", "published", "archived"}:
        raise ValueError("status 只能是 draft / published / archived")
    # 只读 JSON 快照，不惰性加载 `stop_rows` 关系。
    if status == "published" and not exhibition.stops:
        raise ValueError("空展线不能发布，请先补充展项")
    exhibition.status = status


# 学者档案

# 学人档案正文每行一篇论文，分隔符兼容半角与全角竖线。
_PAPER_SPLIT = re.compile(r"\s*[|｜]\s*")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def parse_papers(content: str | None) -> list[dict[str, str]]:
    """把学人档案正文解析成论文列表，缺字段的行仍保留题名。"""
    papers: list[dict[str, str]] = []
    for line in (content or "").splitlines():
        text = line.strip()
        if not text:
            continue
        # 导入侧在超过 200 篇时会追加「…（另有 N 篇未列出）」；它是提示，不是论文。
        if re.fullmatch(r"…（另有 \d+ 篇未列出）", text):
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
    """学者完整档案：论文、期刊、年份、机构与同机构学人；找不到返回 None。"""
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or not is_scholar_source(item.source_url):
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

    # 同机构学人来自真实的「任职于」三元组，不是推测的合作者。
    peers: list[dict] = []
    if org_names:
        peer_rows = (
            await session.execute(
                select(
                    SpecialCollectionItem.id,
                    SpecialCollectionItem.title,
                    func.count(func.distinct(KnowledgeTriple.object)),
                )
                .join(
                    SpecialCollectionItem,
                    SpecialCollectionItem.id == KnowledgeTriple.item_id,
                )
                .where(
                    KnowledgeTriple.predicate == "任职于",
                    KnowledgeTriple.object.in_(org_names),
                    KnowledgeTriple.item_id != item_id,
                    SpecialCollectionItem.collection_type == "hongshu",
                    # 只列有论文档案的学人，避免点进去 404。
                    SpecialCollectionItem.source_url.like(f"{SCHOLAR_SOURCE_PREFIX}%"),
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != ARCHIVED_STATUS,
                    ),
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
        # 字段必须与 TripleOut 完全对齐，id 为必填。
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

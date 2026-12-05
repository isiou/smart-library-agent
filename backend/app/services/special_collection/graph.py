"""特藏领域三元组抽取、实体解析与知识图谱实现"""

from __future__ import annotations

import json
import logging
from collections import Counter

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    KnowledgeEntityAlias,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.prompts.special_prompt import build_triple_system
from app.services.document_service import generate_text
from app.services.graph_alignment import (
    EntityResolver,
    canonical_kind,
    normalize_entity_name,
)
from app.services.special_collection.common import (
    _CONFIDENCE_RANK,
    _GENERIC_KEYWORDS,
    _KIND_RANK,
    ARCHIVED_STATUS,
    COLLECTION_TYPES,
    ENTITY_TYPES,
    TYPE_HONGSHU,
    TYPE_OTHER,
    Triple,
    flatten_keywords,
    is_scholar_source,
)
from app.services.special_collection.indexing import build_item_text
from app.services.special_collection.scholars import parse_papers
from app.utils.executors import run_llm
from app.utils.json_extract import extract_json_array
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)


def _active_items():
    """构造未归档特藏条目的筛选条件"""
    return or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )


def _item_row_to_dict(row) -> dict:
    """将条目查询结果行转换为聚焦视图所需的字典"""
    return {
        "id": row[0],
        "title": row[1],
        "creator": row[2],
        "collection_type": row[3],
        "source_url": row[4],
        "keywords": flatten_keywords(row[5]),
    }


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
    """将自由填写的谓词映射到规范词表，仅作用于 LLM 抽取路径

    Args:
        predicate: 文本结果

    Returns:
        文本结果
    """
    text = (predicate or "").strip()
    if not text:
        return ""
    if text in PREDICATE_ALIASES:
        return PREDICATE_ALIASES[text]
    # 去掉尾部衬词为、是后再查一次别名表
    stripped = text.rstrip("为的是")
    return PREDICATE_ALIASES.get(stripped, text)


def _parse_triples(raw: str) -> list[Triple] | None:
    """解析模型输出的 JSON 数组，解析失败返回 None"""
    try:
        data = extract_json_array(raw or "")
    except ValueError:
        return None

    out: list[Triple] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        subject = str(entry.get("subject") or "").strip()
        # 归一化须在空值检查之前，别名映射为空串属于畸形输入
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
    """移除全部空白字符以供依据逐字匹配"""
    return "".join(str(text or "").split())


def _verified_triples(triples: list[Triple], body: str) -> list[Triple]:
    """仅保留依据可在原文逐字匹配的边"""
    normalized_body = _normalize_evidence(body)
    verified: list[Triple] = []
    for triple in triples:
        evidence = _normalize_evidence(triple.source_span)
        if not evidence:
            logger.warning(
                "丢弃无依据的三元组：%s %s",
                triple.subject,
                triple.predicate,
            )
            continue
        if evidence not in normalized_body:
            logger.warning("丢弃依据非原文的三元组：%s", evidence[:80])
            continue
        verified.append(triple)
    return verified


def extract_triples_for_item(item: SpecialCollectionItem, *, provider: str = "") -> list[Triple] | None:
    """对单个条目同步抽取关系，解析失败返回 None

    Args:
        item: 条目参数
        provider: 文本结果

    Returns:
        处理结果
    """
    body = build_item_text(item)
    if len(body.strip()) < 20:
        return []
    raw = generate_text(build_triple_system(ENTITY_TYPES), body, provider=provider, temperature=0.1)
    parsed = _parse_triples(raw)
    if parsed is None:
        return None
    return _verified_triples(parsed, body)


def _item_institutions(item: SpecialCollectionItem) -> list[str]:
    """从学人档案关键词中提取机构名列表"""
    keywords = item.keywords
    if isinstance(keywords, str):
        try:
            keywords = json.loads(keywords)
        except (TypeError, ValueError) as exc:
            logger.warning("学人档案机构关键词解析失败：%s", exc)
            return []
    if not isinstance(keywords, dict):
        return []
    values = keywords.get("institutions") or []
    if not isinstance(values, list):
        return []
    return [str(value).strip() for value in values if str(value).strip()]


def build_scholar_triples_from_item(item: SpecialCollectionItem) -> list[Triple]:
    """按学人档案结构化字段确定性重建关系，不调用模型

    Args:
        item: 条目参数

    Returns:
        处理结果
    """
    creator = (item.creator or item.title or "").strip()
    if not creator:
        return []
    triples: list[Triple] = []
    seen: set[tuple[str, str, str]] = set()

    def add(subject: str, predicate: str, obj: str, st: str, ot: str, evidence: str) -> None:
        """add信息

        Args:
            subject: 文本结果
            predicate: 文本结果
            obj: 文本结果
            st: 文本结果
            ot: 文本结果
            evidence: 文本结果
        """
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
        add(
            creator,
            "任职于",
            institution,
            "person",
            "org",
            f"作者单位字段 → {institution}",
        )
    for paper in parse_papers(item.content):
        title = paper["title"]
        if not title:
            continue
        add(creator, "发表", title, "person", "work", f"论文题名：{title}")
        if paper["venue"]:
            add(
                title,
                "刊载于",
                paper["venue"],
                "work",
                "work",
                f"期刊名称字段 → {paper['venue']}",
            )
        if paper["year"]:
            add(
                title,
                "发表日期",
                paper["year"],
                "work",
                "time",
                f"发表日期字段 → {paper['year']}",
            )
    return triples


async def rebuild_graph_for_item(
    session: AsyncSession,
    item: SpecialCollectionItem,
    *,
    provider: str = "",
) -> int:
    """替换条目三元组并返回入库条数，学人档案走确定性规则

    Args:
        session: 会话参数
        item: 条目参数
        provider: 文本结果

    Returns:
        整数结果

    Raises:
        ValueError: 异常情形
    """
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
        # 删除与写入必须一起回滚，否则入库失败会清空旧图谱
        await session.rollback()
        raise
    logger.info("条目 %s 生成 %d 条三元组", item.id, len(triples))
    return len(triples)


async def _load_resolver(session: AsyncSession) -> EntityResolver:
    """加载实体别名解析器"""
    rows = (await session.execute(select(KnowledgeEntityAlias.alias, KnowledgeEntityAlias.canonical))).all()
    return EntityResolver(dict(rows))


async def entity_suggestions(session: AsyncSession, query: str, *, limit: int = 10) -> list[dict]:
    """按关联度返回实体候选，LIKE 下推 SQL 并合并别名

    Args:
        session: 会话参数
        query: 文本结果
        limit: 整数结果

    Returns:
        处理结果
    """
    value = (query or "").strip()
    if not value:
        return []
    pattern = like_pattern(value)
    active = _active_items()
    no_self_loop = KnowledgeTriple.subject != KnowledgeTriple.object
    subject_rows = (
        await session.execute(
            select(
                KnowledgeTriple.subject.label("name"),
                func.count(KnowledgeTriple.id).label("n"),
            )
            .join(
                SpecialCollectionItem,
                SpecialCollectionItem.id == KnowledgeTriple.item_id,
            )
            .where(
                KnowledgeTriple.subject.ilike(pattern, escape="\\"),
                active,
                no_self_loop,
            )
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(limit * 3)
        )
    ).all()
    object_rows = (
        await session.execute(
            select(
                KnowledgeTriple.object.label("name"),
                func.count(KnowledgeTriple.id).label("n"),
            )
            .join(
                SpecialCollectionItem,
                SpecialCollectionItem.id == KnowledgeTriple.item_id,
            )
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
    """将用户输入解析为库内实体名，未精确命中时退回最相关候选并标记 fuzzy"""
    variants = resolver.variants(subject)
    if not variants:
        return subject, False
    matched = (
        await session.execute(
            select(func.count(KnowledgeTriple.id))
            .join(
                SpecialCollectionItem,
                SpecialCollectionItem.id == KnowledgeTriple.item_id,
            )
            .where(
                _active_items(),
                or_(
                    KnowledgeTriple.subject.in_(variants),
                    KnowledgeTriple.object.in_(variants),
                ),
                KnowledgeTriple.subject != KnowledgeTriple.object,
            )
        )
    ).scalar() or 0
    if matched:
        return resolver.display(subject), False

    candidates = await entity_suggestions(session, subject, limit=5)
    if not candidates:
        return resolver.display(subject), False
    # 前缀命中取最短实体名，更一般的实体更可能是目标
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
    """判断名称是否在当前筛选范围的活跃三元组中作为实体出现"""
    variants = resolver.variants(name)
    if not variants:
        return False
    conditions = [
        _active_items(),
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
            .join(
                SpecialCollectionItem,
                SpecialCollectionItem.id == KnowledgeTriple.item_id,
            )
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
    """查询关键词命中的条目，先精确匹配 JSON 树文本值再并入子串命中"""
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
    # 并入子串命中以覆盖校主陈嘉庚这类复合关键词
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
        merged.setdefault(row[0], _item_row_to_dict(row))
    return list(merged.values())


async def _entity_kind_overrides(
    session: AsyncSession, resolver: EntityResolver, names: list[str]
) -> dict[str, str]:
    """按实体在活跃资料中出现过的类型投票，取最具体的稳定类型"""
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

    # SQLite 单条语句变量上限 999，变体每批 400 查询
    rows: list[tuple[str, str]] = []
    active = _active_items()
    for start in range(0, len(variants), 400):
        chunk = variants[start : start + 400]
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.subject, KnowledgeTriple.subject_type)
                    .join(
                        SpecialCollectionItem,
                        SpecialCollectionItem.id == KnowledgeTriple.item_id,
                    )
                    .where(active, KnowledgeTriple.subject.in_(chunk))
                    .distinct()
                )
            ).all()
        )
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.object, KnowledgeTriple.object_type)
                    .join(
                        SpecialCollectionItem,
                        SpecialCollectionItem.id == KnowledgeTriple.item_id,
                    )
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
    """取标题或责任者直接包含该实体的条目，供聚焦摘要使用"""
    variants = resolver.variants(name)
    if not variants:
        return []
    conditions = [
        or_(
            SpecialCollectionItem.title.in_(variants),
            SpecialCollectionItem.creator.in_(variants),
        ),
        _active_items(),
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
    return [_item_row_to_dict(row) for row in rows]


def _fuse_edges(
    triples,
    resolver: EntityResolver,
    kind_overrides: dict[str, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """将三元组转换为对齐节点与融合边，合并同端点同谓词的边"""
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

    # 置信度按原始行单独累计，不从融合分支推断
    confidence_by_key: dict[tuple[str, str, str], int] = {}
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        key = (source, target, triple.predicate)
        confidence_by_key[key] = max(
            confidence_by_key.get(key, 0),
            _CONFIDENCE_RANK.get((triple.confidence or "medium").lower(), 2),
        )

    # item_ids 同样按原始行累计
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
    """查找指定端点与标签的边"""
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
    """为关键词生成指向各资料主体实体的星形图"""
    keyword_name = normalize_entity_name(keyword) or str(keyword).strip()
    node_id = f"keyword:{keyword_name}"
    nodes.setdefault(
        node_id,
        {
            "id": node_id,
            # `#` 仅作关键词视觉记号，同名实体由 `load_graph` 直接复用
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
    """汇总聚焦视图的关键词、类别与匹配状态"""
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
    """生成知识图谱可视化邻接数据，筛选下推 SQL 并做实体对齐与关系融合

    Args:
        session: 会话参数
        collection_type: 参数值
        item_id: 参数值
        predicate: 参数值
        subject: 参数值
        keyword: 关键词参数
        limit: 整数结果
        fuse: 布尔结果

    Returns:
        字典结果
    """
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
            # 同名关键词按实体聚焦，避免关键词视图边数过少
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
            session,
            resolver,
            resolved,
            collection_type=collection_type,
            item_id=item_id,
        )

    conditions = [
        _active_items(),
        # 自环是抽取噪声，图与统计口径一并排除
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
                or_(
                    KnowledgeTriple.subject.in_(variants),
                    KnowledgeTriple.object.in_(variants),
                )
            )
        else:
            conditions.append(KnowledgeTriple.id == -1)

    # 无筛选时与 `graph_stats` 同口径，复用索引计数快路径
    unfiltered = len(conditions) == 2
    if unfiltered:
        # 无筛选 COUNT 用 `item_id IN (活跃条目)` 命中索引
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
            .join(
                SpecialCollectionItem,
                SpecialCollectionItem.id == KnowledgeTriple.item_id,
            )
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
            focus_items = [_item_row_to_dict(row) for row in rows]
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

    # 此处关键词已确认非活跃实体，不会与实体节点重复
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
        # 摘要与画布须显示同一关系数，关键词模式多一条关联资料合成边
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
    """统计图谱页头的总量、类别、热门学者、谓词与关键词云

    Args:
        session: 会话参数

    Returns:
        字典结果
    """
    active = _active_items()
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
    # 用 `item_id IN (活跃条目)` 命中索引，避免 JOIN 全表扫描
    active_ids = select(SpecialCollectionItem.id).where(active)
    # 图谱不画自环，页头统计同样排除自环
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

    # 热门学者只统计 subject_type=person，排除论文题名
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

    # 提供按关系类型收窄的筛选项，边量过大时无法直接绘制
    by_predicate = (
        await session.execute(
            select(KnowledgeTriple.predicate, func.count(KnowledgeTriple.id).label("n"))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.predicate)
            .order_by(func.count(KnowledgeTriple.id).desc())
        )
    ).all()

    # 关键词云用 json_tree 摊平两种 JSON 形状并排除导入元数据
    keyword_rows = (
        await session.execute(
            text("""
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
                """),
            {"archived": ARCHIVED_STATUS},
        )
    ).all()
    titles = set((await session.execute(select(SpecialCollectionItem.title).where(active))).scalars().all())
    # 实体关联度用 SQL 分组统计，作为关键词排序信号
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
    # 仅查可能进入关键词云前排的实体类型，避免全量 distinct 扫描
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
    # 优先展示含中文的主题词，出现在条目标题里的词加分
    kind_bonus = {"person": 10, "org": 4, "work": 2, "event": 2}
    scored = [
        (
            name,
            count,
            count
            + (8 if name in titles else 0)
            + min(entity_degree.get(name, 0), 10)
            # 人物与机构加分，避免地点枢纽挤占人物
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
        # 未索引条数提示管理员显式建立向量索引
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

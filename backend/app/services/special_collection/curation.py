"""特藏领域 AI 辅助虚拟策展与展览状态管理"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import Text, cast, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Exhibition,
    ExhibitionStop,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.prompts.special_prompt import CURATION_SYSTEM
from app.services.document_service import generate_text
from app.services.graph_alignment import canonical_kind, normalize_entity_name
from app.services.special_collection.common import (
    ARCHIVED_STATUS,
    COLLECTION_TYPES,
    CURATION_TERM_ALIASES,
    TYPE_OTHER,
    flatten_keywords,
)
from app.services.special_collection.indexing import (
    filter_active_hits,
    retrieve_special,
)
from app.utils.executors import run_llm, run_rag
from app.utils.json_extract import extract_json_object
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)


def _active_items():
    """构造未归档特藏条目的筛选条件"""
    return or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )


@dataclass
class CurationResult:
    """AI 策展结构化结果"""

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
    """将候选藏品渲染为模型输入目录文本"""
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
    """为候选藏品补充少量高价值关系并跳过发表类边"""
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
    """按显式指定、结构化匹配、语义检索、补齐顺序挑选候选藏品"""
    active = _active_items()
    active_ids = set(
        (await session.execute(select(SpecialCollectionItem.id).where(active)))
        .scalars()
        .all()
    )
    ordered_ids: list[int] = []
    scores: dict[int, int] = {}

    def remember(value, score: int = 1) -> None:
        # Chroma 的 item_id 为字符串，需转 int 并先过 SQLite 活跃集
        try:
            item_value = int(value)
        except (TypeError, ValueError):
            return
        # 语义命中可能指向 archived 或已删除条目，任何入口先过 SQLite 活跃集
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

    query_text = "；".join(
        part.strip() for part in (theme, description) if part and part.strip()
    )
    if query_text:
        # 结构化匹配优先于语义检索，主题词更可靠
        terms = [
            term
            for term in re.split(r"[\s，,。；;、与和及]+", query_text)
            if len(term) >= 2
        ][:8]
        for chinese, english in CURATION_TERM_ALIASES.items():
            if chinese in query_text:
                terms.append(english)
        for term in list(dict.fromkeys(terms)):
            pattern = like_pattern(term)
            needle = term.lower()
            lowered_content = func.lower(SpecialCollectionItem.content)
            # 按命中次数排序后再截断，避免按 id 遗漏相关条目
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
                            SpecialCollectionItem.description.ilike(
                                pattern, escape="\\"
                            ),
                            SpecialCollectionItem.creator.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.content.ilike(pattern, escape="\\"),
                            cast(SpecialCollectionItem.keywords, Text).ilike(
                                pattern, escape="\\"
                            ),
                        ),
                    )
                    .order_by(occurrences.desc(), SpecialCollectionItem.id)
                    .limit(80 if needle in {"mangrove", "红树", "红树林"} else 40)
                )
            ).all()
            # 主主题词权重高于泛化词，避免高产无关作者靠数量胜出
            weight = (
                5
                if needle in {"mangrove", "红树", "红树林"}
                else (
                    2
                    if needle
                    in {"coastal", "wetland", "marine", "estuar", "intertidal"}
                    else 1
                )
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
                # 命中次数加分，封顶 20
                score += min(content.count(needle), 20)
                remember(row[0], score=score * weight)

        try:
            hits = await run_rag(retrieve_special, query_text, top_k=min(20, limit))
        except Exception as exc:
            logger.warning("策展语义检索不可用：%s", exc)
            hits = []
        # 向量命中可能是 archived 条目或内容变更后未重建索引的旧向量
        hits = await filter_active_hits(session, hits)
        for hit in hits:
            remember(hit.get("item_id"), score=1)

    if len(ordered_ids) < 3:
        query = select(SpecialCollectionItem.id).where(active)
        if collection_type:
            query = query.where(
                SpecialCollectionItem.collection_type == collection_type
            )
        rows = (
            await session.execute(query.order_by(SpecialCollectionItem.id).limit(limit))
        ).scalars()
        for value in rows:
            remember(value)

    # 按得分排序，显式传入的 item_ids 得分最高并保持在前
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
    """由展项列表生成默认章节"""
    if not stops:
        return []
    return [
        {
            "title": "展线",
            "description": "",
            # stop_orders 对外为 1 基，内部 stop["order"] 为 0 基，不可直接透传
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
    """解析模型策展结果 JSON 并过滤编造的藏品编号，失败返回 None"""
    try:
        data = extract_json_object(raw or "")
    except ValueError:
        return None

    # 章节标题映射到下标，允许在 stop 中用章节名代替数字
    raw_sections = [
        section for section in (data.get("sections") or []) if isinstance(section, dict)
    ]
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
        # 过滤编造的 id，提示词禁止虚构但模型仍可能失手
        if item_id not in valid_ids:
            continue
        section_index = raw_stop.get("section_index")
        if section_index is None:
            section_index = section_titles.get(
                str(raw_stop.get("section") or "").strip(), 0
            )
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
                    "title": str(
                        raw_section.get("title") or f"第 {index + 1} 章"
                    ).strip()[:80],
                    "description": str(raw_section.get("description") or "").strip(),
                    "stop_orders": [
                        order
                        for order, stop in enumerate(stops, 1)
                        if stop["section_index"] == index
                    ],
                }
            )
    else:
        sections = _sections_from_stops(stops)

    tags = [
        str(tag).strip()[:30]
        for tag in (data.get("tags") or [])
        if isinstance(tag, str) and str(tag).strip()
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
    # 按名称去重，模型常重复写同一实体
    graph_nodes = list({node["name"]: node for node in graph_nodes}.values())[:20]

    layout = data.get("layout") if isinstance(data.get("layout"), dict) else {}
    layout = {
        "style": str(layout.get("style") or "线性叙事").strip()[:40],
        "columns": (
            max(1, min(int(layout.get("columns") or 1), 4))
            if str(layout.get("columns") or "1").isdigit()
            else 1
        ),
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


async def _allowed_curation_entities(
    session: AsyncSession, item_ids: list[int]
) -> set[str]:
    """收集候选资料中出现过的实体规范名"""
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
    """按主题挑选藏品并组织展线，生成待审核的策展草稿"""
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
    allowed_entities = await _allowed_curation_entities(
        session, [item.id for item in items]
    )
    # 先收口读事务再等待 LLM，避免长读事务占用连接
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
        logger.warning("策展输出无法解析")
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
    """更新策展元数据，传入 `stops` 时整体替换展项"""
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
                        SpecialCollectionItem.id.in_(
                            [stop["item_id"] for stop in stops]
                        ),
                        _active_items(),
                    )
                )
            )
            .scalars()
            .all()
        )
        missing = [
            stop["item_id"] for stop in stops if stop["item_id"] not in valid_ids
        ]
        if missing:
            raise ValueError(f"展项引用了不存在或已归档的藏品：{missing}")
        if not stops and (exhibition.status or "") == "published":
            raise ValueError("已发布展线不能清空展项")

        section_count = len(exhibition.sections or [])
        max_section = max(section_count - 1, 0)
        await session.execute(
            delete(ExhibitionStop).where(ExhibitionStop.exhibition_id == exhibition.id)
        )
        normalized: list[dict] = []
        for order, stop in enumerate(stops):
            # section_index 超出章节数时夹到最后一章，避免展项无处可挂
            section_index = min(
                max(int(stop.get("section_index") or 0), 0), max_section
            )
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
            # 展项顺序变化时同步重算各章节的 stop_orders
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
    """校验并执行 draft / published / archived 状态流转，空展线不能发布"""
    if status not in {"draft", "published", "archived"}:
        raise ValueError("status 只能是 draft / published / archived")
    # 仅读取 JSON 快照，不触发 stop_rows 关系惰性加载
    if status == "published" and not exhibition.stops:
        raise ValueError("空展线不能发布，请先补充展项")
    exhibition.status = status

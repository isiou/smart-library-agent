"""特藏学人论文解析与画像实现"""

from __future__ import annotations

import logging
import re

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.services.special_collection.common import (
    ARCHIVED_STATUS,
    SCHOLAR_SOURCE_PREFIX,
    is_scholar_source,
)


logger = logging.getLogger(__name__)


_PAPER_SPLIT = re.compile(r"\s*[|｜]\s*")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def parse_papers(content: str | None) -> list[dict[str, str]]:
    """将学人档案正文解析为论文列表，缺字段行仍保留题名

    Args:
        content: 内容参数

    Returns:
        处理结果
    """
    papers: list[dict[str, str]] = []
    for line in (content or "").splitlines():
        text = line.strip()
        if not text:
            continue
        # 导入侧超过 200 篇时追加的省略提示不是论文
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
    """按出现次数降序统计，同次数按名称排序以保证结果稳定可复现"""
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = counts.get(value, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"name": name, "count": count} for name, count in ordered[:limit]]


async def scholar_profile(session: AsyncSession, item_id: int, *, peer_limit: int = 12) -> dict | None:
    """返回学者完整档案，含论文、期刊、年份、机构与同机构学人，找不到返回 None

    Args:
        session: 会话参数
        item_id: 整数结果
        peer_limit: 整数结果

    Returns:
        处理结果
    """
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

    # 同机构学人来自任职于三元组，不是推测的合作者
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
                    # 只列有论文档案的学人，避免出现 404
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
        # 字段须与 TripleOut 对齐，id 必填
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

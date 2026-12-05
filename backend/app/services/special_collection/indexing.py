"""特藏条目正文构造、向量索引与检索"""

from __future__ import annotations

import logging

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    SpecialCollectionItem,
)
from app.services.rag_service import RAGService
from app.services.special_collection.common import (
    ARCHIVED_STATUS,
    BULK_EMBED_MAX_CONTENT,
    COLLECTION_TYPES,
    SPECIAL_COLLECTION_CHROMA,
    TYPE_HONGSHU,
    TYPE_OTHER,
)
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)


def build_item_text(item: SpecialCollectionItem, *, max_content_chars: int | None = None) -> str:
    """构造特藏条目的嵌入文本，元数据前置以主导向量

    Args:
        item: 特藏条目
        max_content_chars: 正文截断长度，None 表示不截断

    Returns:
        文本结果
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
    """重建单个特藏条目的向量索引

    Args:
        item: 特藏条目
        chunked: 是否分块，None 时学人档案单向量加截断，其余类型分块不截断

    Returns:
        写入的向量数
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
    """批量建立特藏条目的向量索引

    Args:
        session: 异步数据库会话
        limit: 最多处理的条目数，None 表示不限
        force: 为 True 时重建已有索引的条目
        include_archived: 是否纳入归档条目，仅重建全部清空集合后需要
        batch_size: 每批读取的条目数
        progress: 进度回调，接收已完成数与总数

    Returns:
        含 total、indexed、skipped、errors 与 vectors 的统计字典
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

    # 先取 id 再按批取整行，避免一次性读入全部正文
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
        # 结束批量读取的读事务，避免本批嵌入共用一个快照
        await session.commit()
        for item in batch_items:
            if session.in_transaction():
                await session.commit()
            done = stats["indexed"] + stats["skipped"] + stats["errors"] + 1
            try:
                written = await run_rag(index_item, item)
            except Exception as exc:
                # 单条出错不能中断整批重建
                logger.warning("条目 %s 重建索引失败：%s", item.id, exc)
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
    """仅在特藏范围内语义检索，调用方须再用 `filter_active_hits()` 过滤

    Args:
        query: 文本结果
        top_k: 整数结果
        collection_type: 参数值

    Returns:
        处理结果
    """
    from app.services.rag_service import RAGService

    where = {"category": collection_type} if collection_type in COLLECTION_TYPES else None
    # 分块条目可能重复出现，先多取再按 item 去重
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
        # 0 是合法 id，缺 id 的行用临时键参与去重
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
    """将命中元数据中的条目编号转为整型，失败返回 None"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def filter_active_hits(session: AsyncSession, hits: list[dict]) -> list[dict]:
    """过滤归档、SQLite 中缺失及尚未重建索引的向量命中

    Args:
        session: 会话参数
        hits: 参数值

    Returns:
        处理结果
    """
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

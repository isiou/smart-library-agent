"""特藏数字人文接口（Tier 2.5）。

赛题方向「（三）2 数字人文与特藏活化」：特藏整理、知识图谱、AI 辅助策展。

读写权限分开：检索面向所有读者（包括游客，特藏本来就是给读者用的），
录入、重建图谱与策展生成需要管理员。
"""

import asyncio
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Exhibition,
    ExhibitionStop,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.database.session import get_session
from app.schemas.special_collection import (
    CurationRequest,
    ExhibitionOut,
    GraphOut,
    GraphStatsOut,
    ScholarProfileOut,
    SpecialCollectionCreate,
    SpecialCollectionImportRequest,
    SpecialCollectionOut,
    SpecialCollectionSearchOut,
    SpecialCollectionUpdate,
    TripleOut,
)
from app.services import special_collection_service as scs
from app.services.document_service import DocumentService
from app.utils.auth import get_current_user, get_optional_user, require_admin
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/special-collections", tags=["special-collections"])


async def _triple_counts(session: AsyncSession, item_ids: list[int]) -> dict[int, int]:
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(KnowledgeTriple.item_id, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(item_ids))
            .group_by(KnowledgeTriple.item_id)
        )
    ).all()
    return dict(rows)


def _to_out(item: SpecialCollectionItem, triple_count: int = 0) -> SpecialCollectionOut:
    return SpecialCollectionOut(
        id=item.id,
        title=item.title,
        collection_type=item.collection_type,
        collection_type_label=scs.COLLECTION_TYPES.get(item.collection_type, "特藏"),
        creator=item.creator,
        era=item.era,
        language=item.language,
        carrier=item.carrier,
        description=item.description,
        content=item.content,
        source_url=item.source_url,
        keywords=item.keywords,
        is_vectorized=bool(item.is_vectorized),
        status=item.status or "completed",
        triple_count=triple_count,
    )


@router.get("/types")
async def list_types():
    """特藏类别字典（供前端下拉与筛选使用）。"""
    return [{"value": k, "label": v} for k, v in scs.COLLECTION_TYPES.items()]


@router.get("/search", response_model=SpecialCollectionSearchOut)
async def search(
    q: str = Query(default=""),
    collection_type: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """按元数据检索特藏（结构化检索）。

    语义检索走 ``/semantic``：两者分开是因为按题名/责任者精确查找与
    "找找和闽南移民有关的资料"是两种不同的需求。
    """
    query = select(SpecialCollectionItem)
    if q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        query = query.where(
            or_(
                SpecialCollectionItem.title.ilike(pattern, escape="\\"),
                SpecialCollectionItem.creator.ilike(pattern, escape="\\"),
                SpecialCollectionItem.description.ilike(pattern, escape="\\"),
                SpecialCollectionItem.era.ilike(pattern, escape="\\"),
            )
        )
    if collection_type:
        query = query.where(SpecialCollectionItem.collection_type == collection_type)

    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    rows = (
        (
            await session.execute(
                query.order_by(SpecialCollectionItem.id.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )

    counts = await _triple_counts(session, [r.id for r in rows])
    return SpecialCollectionSearchOut(
        items=[_to_out(r, counts.get(r.id, 0)).model_dump() for r in rows],
        total=total,
        page=page,
    )


@router.get("/semantic")
async def semantic_search(
    q: str = Query(..., min_length=1),
    top_k: int = Query(default=5, ge=1, le=20),
    _current_user=Depends(get_optional_user),
):
    """特藏语义检索（向量 + 元数据）。"""
    try:
        hits = await asyncio.to_thread(scs.retrieve_special, q, top_k=top_k)
    except Exception as exc:
        logger.exception("special collection semantic search failed")
        raise HTTPException(status_code=503, detail=f"特藏检索服务不可用：{exc}") from exc
    return {"query": q, "items": hits}


@router.get("/graph", response_model=GraphOut)
async def graph(
    collection_type: str | None = None,
    item_id: int | None = None,
    predicate: str | None = Query(
        default=None, description="只看某一类关系（发表 / 刊载于 / 任职于 / 发表日期 …）"
    ),
    subject: str | None = Query(default=None, description="以某个实体为中心的自我网络（匹配起点或终点）"),
    limit: int = Query(default=300, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """知识图谱邻接数据（供前端力导向图渲染）。

    图谱有约 40 万条边，而单次响应上限 1000 条（默认 300）—— 浏览器渲染不了更多，
    「全量显示」本身也不可读。所以 `predicate` 与 `subject` 是**必备的筛选手段**，
    不是可选装饰。
    """
    return GraphOut(
        **await scs.load_graph(
            session,
            collection_type=collection_type,
            item_id=item_id,
            predicate=predicate,
            subject=subject,
            limit=limit,
        )
    )


@router.get("/graph/stats", response_model=GraphStatsOut)
async def graph_stats(
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    return GraphStatsOut(**await scs.graph_stats(session))


@router.get("/exhibitions", response_model=list[ExhibitionOut])
async def list_exhibitions(
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    rows = (
        (await session.execute(select(Exhibition).order_by(Exhibition.id.desc()).limit(50))).scalars().all()
    )
    return [
        ExhibitionOut(
            id=row.id,
            title=row.title,
            theme=row.theme,
            narrative=row.narrative,
            provider=row.provider,
            stops=row.stops or [],
            created_at=row.created_at.isoformat() if row.created_at else None,
        )
        for row in rows
    ]


@router.get("/exhibitions/{exhibition_id}", response_model=ExhibitionOut)
async def get_exhibition(
    exhibition_id: int,
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """一条展线，展项按动线顺序返回，并带上藏品元数据。"""
    row = (
        await session.execute(select(Exhibition).where(Exhibition.id == exhibition_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Exhibition not found")

    stops = (
        await session.execute(
            select(ExhibitionStop, SpecialCollectionItem)
            .outerjoin(SpecialCollectionItem, SpecialCollectionItem.id == ExhibitionStop.item_id)
            .where(ExhibitionStop.exhibition_id == exhibition_id)
            .order_by(ExhibitionStop.order_index)
        )
    ).all()

    return ExhibitionOut(
        id=row.id,
        title=row.title,
        theme=row.theme,
        narrative=row.narrative,
        provider=row.provider,
        stops=[
            {
                "order": stop.order_index,
                "item_id": stop.item_id,
                "title": stop.title,
                "caption": stop.caption,
                "item_title": item.title if item else None,
                "collection_type": item.collection_type if item else None,
                "collection_type_label": scs.COLLECTION_TYPES.get(item.collection_type if item else "", ""),
                "creator": item.creator if item else None,
                "era": item.era if item else None,
            }
            for stop, item in stops
        ],
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


@router.post("/exhibitions", response_model=ExhibitionOut)
async def create_exhibition(
    body: CurationRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
    _admin=Depends(require_admin),
):
    """AI 辅助虚拟策展：自动选题、排布动线、撰写策展叙述。"""
    if body.collection_type and body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="Unknown collection_type")
    try:
        exhibition = await scs.generate_exhibition(
            session,
            theme=body.theme,
            collection_type=body.collection_type,
            user_id=current_user.id,
        )
    except Exception as exc:
        logger.exception("curation failed")
        raise HTTPException(status_code=503, detail=f"策展生成失败：{exc}") from exc

    if exhibition is None:
        raise HTTPException(
            status_code=422,
            detail="没有可用于策展的特藏资料，或模型输出无法解析。请先录入特藏资料后重试。",
        )

    return ExhibitionOut(
        id=exhibition.id,
        title=exhibition.title,
        theme=exhibition.theme,
        narrative=exhibition.narrative,
        provider=exhibition.provider,
        stops=exhibition.stops or [],
        created_at=exhibition.created_at.isoformat() if exhibition.created_at else None,
    )


@router.post("", response_model=SpecialCollectionOut, status_code=201)
async def create_item(
    body: SpecialCollectionCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    if body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"collection_type must be one of {', '.join(scs.COLLECTION_TYPES)}",
        )
    item = SpecialCollectionItem(
        title=body.title,
        collection_type=body.collection_type,
        creator=body.creator,
        era=body.era,
        language=body.language,
        carrier=body.carrier,
        description=body.description,
        content=body.content,
        source_url=body.source_url,
        keywords=body.keywords,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        logger.warning("Special collection indexing failed for %s: %s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    return _to_out(item)


@router.post("/import")
async def import_special(
    body: SpecialCollectionImportRequest,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """导入特藏资料：从公众号文章抓取，或直接粘贴正文。

    复用通用知识库的抓取与清洗管线（含 SSRF 校验与非文章内容检测），
    因为特藏资料的来源形态和普通资料是一样的。
    """
    if body.url:
        try:
            text = await asyncio.to_thread(DocumentService.scrape_wechat_url, body.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        title = body.title or "特藏资料"
        source_url = body.url
    elif body.content:
        text = body.content
        title = body.title or "特藏资料"
        source_url = None
    else:
        raise HTTPException(status_code=400, detail="Provide url or content")

    if body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="Unknown collection_type")

    item = SpecialCollectionItem(
        title=title,
        collection_type=body.collection_type,
        creator=body.creator,
        era=body.era,
        carrier=body.carrier,
        content=text,
        source_url=source_url,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        logger.warning("Special collection indexing failed for %s: %s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    return {"item_id": item.id, "indexed": written > 0, "chars": len(text)}


@router.put("/{item_id}", response_model=SpecialCollectionOut)
async def update_item(
    item_id: int,
    body: SpecialCollectionUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")

    if body.collection_type is not None and body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="Unknown collection_type")

    updates = body.model_dump(exclude_unset=True, exclude_none=True)
    graph_source_changed = any(
        field_name in updates and updates[field_name] != getattr(item, field_name)
        for field_name in ("title", "creator", "content")
    )
    if graph_source_changed:
        # Existing relations cite the old source text. Remove them in the same
        # transaction as the edit so the graph cannot present stale evidence.
        await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
    for field_name, value in updates.items():
        setattr(item, field_name, value)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        item.is_vectorized = False
        await session.commit()
        raise HTTPException(
            status_code=500,
            detail=f"内容已保存，但重建特藏索引失败：{exc}。原有索引未被破坏。",
        ) from exc

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    counts = await _triple_counts(session, [item.id])
    return _to_out(item, counts.get(item.id, 0))


@router.delete("/{item_id}")
async def delete_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")

    # Vectors first: a failure here must not leave the row deleted with orphaned
    # vectors still answering queries.
    try:
        await asyncio.to_thread(scs.RAGService.delete_entry_vectors, item_id, scs.SPECIAL_COLLECTION_CHROMA)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"删除向量失败：{exc}") from exc

    await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id))
    await session.delete(item)
    await session.commit()
    return {"deleted": True}


@router.get("/{item_id}", response_model=SpecialCollectionOut)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    counts = await _triple_counts(session, [item.id])
    return _to_out(item, counts.get(item.id, 0))


@router.get("/{item_id}/triples", response_model=list[TripleOut])
async def item_triples(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    rows = (
        (
            await session.execute(
                select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id).order_by(KnowledgeTriple.id)
            )
        )
        .scalars()
        .all()
    )
    return [
        TripleOut(
            id=row.id,
            subject=row.subject,
            predicate=row.predicate,
            object=row.object,
            subject_type=row.subject_type,
            object_type=row.object_type,
            confidence=row.confidence,
            source_span=row.source_span,
            item_id=row.item_id,
        )
        for row in rows
    ]


@router.get("/{item_id}/profile", response_model=ScholarProfileOut)
async def scholar_profile_endpoint(
    item_id: int,
    session: AsyncSession = Depends(get_session),
):
    """学者的完整档案：论文列表、期刊分布、机构，以及同机构的其他学人。

    论文从 `content` 确定性解析（不是 AI 生成）—— 学人档案的正文每行就是一篇论文。
    同机构学人来自 `任职于` 三元组，是数据里真实存在的关系。
    """
    profile = await scs.scholar_profile(session, item_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    return profile


@router.post("/{item_id}/extract")
async def extract_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """对该特藏资料运行知识抽取，重建它的三元组。

    抽取会**替换**而不是追加，否则重复运行会累积近似重复的关系。
    """
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    try:
        count = await scs.rebuild_graph_for_item(session, item)
    except Exception as exc:
        logger.exception("triple extraction failed")
        raise HTTPException(status_code=503, detail=f"知识抽取失败：{exc}") from exc
    return {"item_id": item_id, "triples": count}


@router.post("/graph/rebuild")
async def rebuild_graph(
    collection_type: str | None = None,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """批量重建知识图谱（逐条抽取，失败不中断整批）。"""
    query = select(SpecialCollectionItem)
    if collection_type:
        query = query.where(SpecialCollectionItem.collection_type == collection_type)
    items = (await session.execute(query)).scalars().all()

    ok = 0
    failed: list[dict] = []
    total_triples = 0
    for item in items:
        try:
            total_triples += await scs.rebuild_graph_for_item(session, item)
            ok += 1
        except Exception as exc:
            failed.append({"item_id": item.id, "error": str(exc)})

    return {
        "items": len(items),
        "extracted": ok,
        "failed": len(failed),
        "errors": failed[:10],
        "triples": total_triples,
        "generated_at": datetime.now(UTC).isoformat(),
    }


@router.post("/reindex")
async def reindex_vectors(
    limit: int | None = Query(default=None, ge=1, le=20000, description="只处理前 N 条（试跑用）"),
    force: bool = Query(default=False, description="连已标记索引过的也重做"),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """批量建立特藏向量索引（管理员）。

    **导入不会自动建立索引** —— `import_lib_data.py` 只写 SQLite 行并把
    `is_vectorized` 置为 False。在此之前没有任何批量补索引的入口，10,417 条导入的
    学人档案对语义检索完全不可见（知识库与规章都有 `reindex-all`，特藏没有）。

    未分块 + 正文截断（见 `BULK_EMBED_MAX_CONTENT`），10,417 条约 25 分钟。
    逐条失败不中断整批；`replace_entry_vectors` 先嵌入再删旧向量，
    所以嵌入失败不会把条目从检索中抹掉。
    """
    stats = await scs.reindex_items(session, limit=limit, force=force)
    return {**stats, "generated_at": datetime.now(UTC).isoformat()}

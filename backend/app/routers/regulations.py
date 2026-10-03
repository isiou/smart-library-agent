import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Regulation
from app.database.session import get_session
from app.schemas.regulation import (
    RegulationCreate,
    RegulationResponse,
    RegulationSearchResult,
    RegulationUpdate,
)
from app.services.rag_service import RAGService
from app.utils.auth import get_optional_user, require_admin
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/regulations", tags=["regulations"])


@router.get("/search", response_model=RegulationSearchResult)
async def search_regulations(
    q: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    query = select(Regulation)
    count_query = select(func.count(Regulation.id))

    if q:
        filter_expr = or_(
            Regulation.title.like(f"%{escape_like(q)}%", escape="\\"),
            Regulation.content.like(f"%{escape_like(q)}%", escape="\\"),
        )
        query = query.where(filter_expr)
        count_query = count_query.where(filter_expr)
    if category:
        query = query.where(Regulation.category == category)
        count_query = count_query.where(Regulation.category == category)

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(Regulation.title).offset((page - 1) * size).limit(size)
    result = await session.execute(query)
    regulations = result.scalars().all()

    return RegulationSearchResult(
        items=[RegulationResponse.model_validate(r) for r in regulations],
        total=total,
    )


@router.get("/{regulation_id}", response_model=RegulationResponse)
async def get_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="Regulation not found")
    return RegulationResponse.model_validate(regulation)


@router.post("", response_model=RegulationResponse, status_code=201)
async def create_regulation(
    body: RegulationCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """创建新规章制度（仅管理员）。"""
    regulation = Regulation(
        title=body.title,
        content=body.content,
        category=body.category,
        effective_date=body.effective_date,
    )
    session.add(regulation)
    await session.commit()
    await session.refresh(regulation)

    # Vectorize into the ChromaDB regulations collection. A failure leaves
    # is_vectorized=False rather than claiming success.
    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=regulation.id,
            content=body.content,
            title=body.title,
            category=body.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=True,
        )
    except Exception as e:
        logger.warning("Failed to vectorize regulation %s: %s", regulation.id, e)
        written = 0

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)

    return RegulationResponse.model_validate(regulation)


@router.put("/{regulation_id}", response_model=RegulationResponse)
async def update_regulation(
    regulation_id: int,
    body: RegulationUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新规章制度（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="Regulation not found")

    if body.title is not None:
        regulation.title = body.title
    if body.content is not None:
        regulation.content = body.content
    if body.category is not None:
        regulation.category = body.category
    if body.effective_date is not None:
        regulation.effective_date = body.effective_date

    await session.commit()
    await session.refresh(regulation)

    # Re-vectorize. embed-then-delete is the whole point: this used to delete the
    # old vectors FIRST and then swallow an embedding failure, so a failed update
    # returned 200 with is_vectorized=true while the regulation had zero vectors
    # and had silently vanished from search.
    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=regulation.id,
            content=regulation.content,
            title=regulation.title,
            category=regulation.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=True,
        )
    except Exception as e:
        regulation.is_vectorized = False
        await session.commit()
        logger.warning("Failed to re-vectorize regulation %s: %s", regulation.id, e)
        raise HTTPException(
            status_code=500,
            detail=(f"内容已保存，但重建向量索引失败：{e}。原有索引未被破坏，请稍后重试。"),
        ) from e

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)
    return RegulationResponse.model_validate(regulation)


@router.delete("/{regulation_id}")
async def delete_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除规章制度（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="Regulation not found")

    # Remove from ChromaDB before deleting SQL row, so failures do not leave
    # orphaned vectors that are no longer reachable from the database.
    try:
        import asyncio

        deleted_vectors = await asyncio.to_thread(
            RAGService.delete_entry_vectors, regulation_id, "regulations"
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).exception(
            "Failed to delete regulation %s vectors from ChromaDB", regulation_id
        )
        raise HTTPException(status_code=500, detail=f"Failed to delete vectors: {e}") from e

    await session.delete(regulation)
    await session.commit()

    return {"deleted": True, "deleted_vectors": deleted_vectors}


@router.post("/{regulation_id}/reindex")
async def reindex_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建单条规章的向量索引（仅管理员）。"""
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    reg = result.scalar_one_or_none()
    if not reg:
        raise HTTPException(status_code=404, detail="Regulation not found")
    if not reg.content.strip():
        raise HTTPException(status_code=400, detail="Regulation content is empty")

    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=reg.id,
            content=reg.content,
            title=reg.title,
            category=reg.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=True,
        )
    except Exception as e:
        reg.is_vectorized = False
        await session.commit()
        logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
        raise HTTPException(
            status_code=500,
            detail=f"重建索引失败：{e}。原有索引未被破坏。",
        ) from e

    reg.is_vectorized = written > 0
    await session.commit()
    if written == 0:
        raise HTTPException(status_code=422, detail="该规章内容为空，没有可索引的内容")
    return {"status": "indexed", "regulation_id": regulation_id, "vectors": written}


@router.post("/reindex-all")
async def reindex_regulations(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建所有规章制度的向量索引（仅管理员）。"""
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    result = await session.execute(select(Regulation))
    regulations = result.scalars().all()

    # The collection is deliberately NOT cleared up front: doing so destroyed the
    # entire index and still returned 200 when the embedding backend was down.
    # replace_entry_vectors embeds per entry before replacing that entry's vectors.
    indexed = 0
    errors = 0
    for reg in regulations:
        if not reg.content.strip():
            reg.is_vectorized = False
            continue
        try:
            written = await asyncio.to_thread(
                RAGService.replace_entry_vectors,
                entry_id=reg.id,
                content=reg.content,
                title=reg.title,
                category=reg.category or "general",
                source="manual",
                collection_name="regulations",
                chunked=True,
            )
            reg.is_vectorized = written > 0
            if written:
                indexed += 1
        except Exception as e:
            reg.is_vectorized = False
            logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
            errors += 1

    await session.commit()
    return {
        "total": len(regulations),
        "indexed": indexed,
        "errors": errors,
        # `cleared` is gone by design: the collection is no longer wiped before
        # rebuilding, so there is nothing to report.
        "failed": errors,
    }

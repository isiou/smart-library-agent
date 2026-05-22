from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import escape_like
from app.database.models import Regulation
from app.database.session import get_session
from app.schemas.regulation import (
    RegulationCreate,
    RegulationResponse,
    RegulationSearchResult,
    RegulationUpdate,
)
from app.services.document_service import DocumentService
from app.services.rag_service import RAGService
from app.utils.auth import get_optional_user, require_admin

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
        filter_cat = Regulation.category.like(f"%{escape_like(category)}%", escape="\\")
        query = query.where(filter_cat)
        count_query = count_query.where(filter_cat)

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
    result = await session.execute(
        select(Regulation).where(Regulation.id == regulation_id)
    )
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

    # Vectorize to ChromaDB regulations collection
    try:
        import asyncio

        chunks = await asyncio.to_thread(DocumentService.chunk_document, body.content)
        metadatas = [
            {
                "entry_id": str(regulation.id),
                "chunk_index": i,
                "total_chunks": len(chunks),
                "source": "manual",
                "category": body.category,
            }
            for i in range(len(chunks))
        ]
        await asyncio.to_thread(
            RAGService.embed_and_store, chunks, metadatas, body.title, "regulations"
        )
        regulation.is_vectorized = True
        await session.commit()
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Failed to vectorize regulation %s", regulation.id
        )

    return RegulationResponse.model_validate(regulation)


@router.put("/{regulation_id}", response_model=RegulationResponse)
async def update_regulation(
    regulation_id: int,
    body: RegulationUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新规章制度（仅管理员）。"""
    result = await session.execute(
        select(Regulation).where(Regulation.id == regulation_id)
    )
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

    # Re-vectorize: delete old, insert new
    try:
        import asyncio

        await asyncio.to_thread(
            RAGService.delete_entry_vectors, regulation_id, "regulations"
        )
        chunks = await asyncio.to_thread(
            DocumentService.chunk_document, regulation.content
        )
        metadatas = [
            {
                "entry_id": str(regulation.id),
                "chunk_index": i,
                "total_chunks": len(chunks),
                "source": "manual",
                "category": regulation.category,
            }
            for i in range(len(chunks))
        ]
        await asyncio.to_thread(
            RAGService.embed_and_store,
            chunks,
            metadatas,
            regulation.title,
            "regulations",
        )
        regulation.is_vectorized = True
        await session.commit()
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Failed to re-vectorize regulation %s", regulation.id
        )

    return RegulationResponse.model_validate(regulation)


@router.delete("/{regulation_id}")
async def delete_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除规章制度（仅管理员）。"""
    result = await session.execute(
        select(Regulation).where(Regulation.id == regulation_id)
    )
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
        raise HTTPException(
            status_code=500, detail=f"Failed to delete vectors: {e}"
        ) from e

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
    result = await session.execute(
        select(Regulation).where(Regulation.id == regulation_id)
    )
    reg = result.scalar_one_or_none()
    if not reg:
        raise HTTPException(status_code=404, detail="Regulation not found")
    if not reg.content.strip():
        raise HTTPException(status_code=400, detail="Regulation content is empty")

    try:
        await asyncio.to_thread(
            RAGService.delete_entry_vectors, regulation_id, "regulations"
        )
        chunks = await asyncio.to_thread(DocumentService.chunk_document, reg.content)
        metadatas = [
            {
                "entry_id": str(reg.id),
                "chunk_index": i,
                "total_chunks": len(chunks),
                "source": "manual",
                "category": reg.category,
            }
            for i in range(len(chunks))
        ]
        await asyncio.to_thread(
            RAGService.embed_and_store, chunks, metadatas, reg.title, "regulations"
        )
        reg.is_vectorized = True
        await session.commit()
    except Exception as e:
        logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
        raise HTTPException(status_code=500, detail=f"Reindex failed: {e}") from e

    return {"status": "indexed", "regulation_id": regulation_id}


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
    cleared = await asyncio.to_thread(
        RAGService.clear_collection_vectors, "regulations"
    )

    indexed = 0
    errors = 0
    for reg in regulations:
        if not reg.content.strip():
            continue
        try:
            chunks = await asyncio.to_thread(
                DocumentService.chunk_document, reg.content
            )
            metadatas = [
                {
                    "entry_id": str(reg.id),
                    "chunk_index": i,
                    "total_chunks": len(chunks),
                    "source": "manual",
                    "category": reg.category,
                }
                for i in range(len(chunks))
            ]
            await asyncio.to_thread(
                RAGService.embed_and_store, chunks, metadatas, reg.title, "regulations"
            )
            reg.is_vectorized = True
            indexed += 1
        except Exception as e:
            logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
            errors += 1

    await session.commit()
    return {
        "total": len(regulations),
        "indexed": indexed,
        "errors": errors,
        "cleared": cleared,
    }

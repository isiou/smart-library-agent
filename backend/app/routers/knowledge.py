import asyncio
import logging
import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import MAX_UPLOAD_SIZE_MB, UPLOAD_DIR, escape_like
from app.database.models import KnowledgeEntry
from app.database.sqlite import get_session
from app.schemas.knowledge import (
    KnowledgeEntryCreate,
    KnowledgeEntryResponse,
    KnowledgeEntryUpdate,
    WechatImportRequest,
)
from app.services.document_service import DocumentService
from app.services.rag_service import RAGService
from app.utils.auth import get_current_user, require_admin

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


@router.get("")
async def list_entries(
    page: int = 1,
    size: int = 20,
    q: str = "",
    category: str = "",
    source: str = "",
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    query = select(KnowledgeEntry)
    count_query = select(func.count(KnowledgeEntry.id))

    if q:
        filter_expr = or_(
            KnowledgeEntry.title.like(f"%{escape_like(q)}%", escape="\\"),
            KnowledgeEntry.content.like(f"%{escape_like(q)}%", escape="\\"),
        )
        query = query.where(filter_expr)
        count_query = count_query.where(filter_expr)
    if category:
        query = query.where(KnowledgeEntry.category == category)
        count_query = count_query.where(KnowledgeEntry.category == category)
    if source:
        query = query.where(KnowledgeEntry.source == source)
        count_query = count_query.where(KnowledgeEntry.source == source)

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = (
        query.order_by(KnowledgeEntry.updated_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    result = await session.execute(query)
    entries = result.scalars().all()

    return {
        "items": [KnowledgeEntryResponse.model_validate(e) for e in entries],
        "total": total,
        "page": page,
    }


@router.post("", response_model=KnowledgeEntryResponse)
async def create_entry(
    body: KnowledgeEntryCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    entry = KnowledgeEntry(
        title=body.title,
        content=body.content,
        category=body.category,
        source=body.source,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    try:
        await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        logging.getLogger(__name__).warning(
            "Vectorization failed for entry %s: %s", entry.id, e
        )

    return KnowledgeEntryResponse.model_validate(entry)


@router.put("/{entry_id}", response_model=KnowledgeEntryResponse)
async def update_entry(
    entry_id: int,
    body: KnowledgeEntryUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(
        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
    )
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    if body.title is not None:
        entry.title = body.title
    if body.content is not None:
        entry.content = body.content
    if body.category is not None:
        entry.category = body.category

    await session.commit()
    await session.refresh(entry)

    try:
        await asyncio.to_thread(RAGService.delete_from_collection, entry.id)
        await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        logging.getLogger(__name__).warning(
            "Re-vectorization failed for entry %s: %s", entry.id, e
        )

    return KnowledgeEntryResponse.model_validate(entry)


@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(
        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
    )
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    await asyncio.to_thread(RAGService.delete_from_collection, entry_id)
    await session.delete(entry)
    await session.commit()
    return {"deleted": True}


@router.post("/upload-pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    category: str = Form("general"),
    refine: bool = Form(False),
    refine_provider: str = Form("ollama"),
    deepseek_api_key: str = Form(""),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    content = await file.read()
    max_bytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=400, detail=f"File exceeds {MAX_UPLOAD_SIZE_MB}MB limit"
        )
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400, detail="File does not appear to be a valid PDF"
        )

    import aiofiles

    safe_filename = f"{uuid.uuid4().hex}_{os.path.basename(file.filename)}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    title = file.filename.replace(".pdf", "")

    # Create entry immediately — return to client without waiting for vectorization
    entry = KnowledgeEntry(
        title=title,
        content="",  # will be filled by background task
        category=category,
        source="pdf",
        is_vectorized=False,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    entry_id = entry.id

    # Background: extract text, optionally refine, vectorize
    async def _process_pdf():
        from app.database.models import KnowledgeEntry
        from app.database.sqlite import async_session as bg_session_factory

        try:
            text = await asyncio.to_thread(
                DocumentService.extract_text_from_pdf, file_path
            )

            if refine and refine_provider == "deepseek" and deepseek_api_key:
                # --- DeepSeek JSON entry path ---
                entries = await asyncio.to_thread(
                    DocumentService.parse_document_to_entries, text, deepseek_api_key
                )

                if not entries:
                    logging.getLogger(__name__).warning(
                        "DeepSeek returned no entries for PDF %s", entry_id
                    )
                    return

                async with bg_session_factory() as bg_session:
                    # Delete placeholder entry
                    result = await bg_session.execute(
                        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                    )
                    placeholder = result.scalar_one_or_none()
                    if placeholder:
                        await bg_session.delete(placeholder)
                        await bg_session.flush()

                    # Create individual KnowledgeEntry rows
                    new_ids: list[int] = []
                    for ed in entries:
                        new_entry = KnowledgeEntry(
                            title=ed["title"],
                            content=ed["content"],
                            category=category,
                            source="pdf",
                        )
                        bg_session.add(new_entry)
                        await bg_session.flush()
                        new_ids.append(new_entry.id)

                    await bg_session.commit()

                    # Vectorize each new entry
                    for nid in new_ids:
                        try:
                            vec_result = await bg_session.execute(
                                select(KnowledgeEntry).where(KnowledgeEntry.id == nid)
                            )
                            vec_entry = vec_result.scalar_one_or_none()
                            if vec_entry:
                                await asyncio.to_thread(_vectorize_entry, vec_entry)
                        except Exception as e:
                            logging.getLogger(__name__).warning(
                                "Vectorization failed for entry %d: %s", nid, e
                            )

            elif refine:
                # --- Ollama refine path (unchanged) ---
                refined_text = await asyncio.to_thread(
                    DocumentService.refine_document,
                    text,
                    refine_provider,
                    deepseek_api_key,
                )
                content_text = refined_text
                chunks = [c.strip() for c in refined_text.split("\n---\n") if c.strip()]

                async with bg_session_factory() as bg_session:
                    result = await bg_session.execute(
                        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                    )
                    bg_entry = result.scalar_one_or_none()
                    if bg_entry:
                        bg_entry.content = content_text
                        metadatas = [
                            {
                                "entry_id": str(entry_id),
                                "chunk_index": i,
                                "total_chunks": len(chunks),
                                "source": "pdf",
                                "category": category,
                            }
                            for i in range(len(chunks))
                        ]
                        await asyncio.to_thread(
                            RAGService.embed_and_store, chunks, metadatas, title
                        )
                        bg_entry.is_vectorized = True
                        await bg_session.commit()
            else:
                # --- No-refine path (unchanged) ---
                content_text = text
                chunks = await asyncio.to_thread(DocumentService.chunk_document, text)

                async with bg_session_factory() as bg_session:
                    result = await bg_session.execute(
                        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                    )
                    bg_entry = result.scalar_one_or_none()
                    if bg_entry:
                        bg_entry.content = content_text
                        metadatas = [
                            {
                                "entry_id": str(entry_id),
                                "chunk_index": i,
                                "total_chunks": len(chunks),
                                "source": "pdf",
                                "category": category,
                            }
                            for i in range(len(chunks))
                        ]
                        await asyncio.to_thread(
                            RAGService.embed_and_store, chunks, metadatas, title
                        )
                        bg_entry.is_vectorized = True
                        await bg_session.commit()
        except Exception:
            logging.getLogger(__name__).warning(
                "Background PDF processing failed for entry %s", entry_id, exc_info=True
            )

    from app.main import track_background_task

    track_background_task(_process_pdf())

    return {"entry_id": entry_id, "status": "processing", "refined": refine}


@router.post("/import-wechat")
async def import_wechat(
    body: WechatImportRequest,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    if body.url:
        try:
            text = await asyncio.to_thread(DocumentService.scrape_wechat_url, body.url)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        title = body.title or "公众号文章"
        source = "wechat"
        source_url = body.url
    elif body.content:
        text = body.content
        title = body.title or "手动导入"
        source = "manual"
        source_url = None
    else:
        raise HTTPException(status_code=400, detail="Provide url or content")

    entry = KnowledgeEntry(
        title=title,
        content=text,
        category="general",
        source=source,
        source_url=source_url,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    chunks = await asyncio.to_thread(DocumentService.chunk_document, text)
    metadatas = [
        {
            "entry_id": str(entry.id),
            "chunk_index": i,
            "total_chunks": len(chunks),
            "source": source,
            "category": "general",
        }
        for i in range(len(chunks))
    ]
    await asyncio.to_thread(RAGService.embed_and_store, chunks, metadatas, entry.title)

    entry.is_vectorized = True
    await session.commit()

    return KnowledgeEntryResponse.model_validate(entry)


@router.post("/{entry_id}/reindex")
async def reindex_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(
        select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
    )
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    try:
        await asyncio.to_thread(RAGService.delete_from_collection, entry_id)
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Reindex failed (delete): {e}"
        ) from e

    try:
        await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        raise HTTPException(
            status_code=500, detail=f"Reindex failed (embed): {e}"
        ) from e

    entry.is_vectorized = True
    await session.commit()
    return {"entry_id": entry_id, "status": "indexed"}


@router.post("/reindex-all")
async def reindex_all(
    session: AsyncSession = Depends(get_session), _admin=Depends(require_admin)
):
    result = await session.execute(select(KnowledgeEntry))
    entries = result.scalars().all()
    indexed = 0
    errors = []
    for entry in entries:
        try:
            await asyncio.to_thread(RAGService.delete_from_collection, entry.id)
            await asyncio.to_thread(_vectorize_entry, entry)
            entry.is_vectorized = True
            indexed += 1
        except Exception as e:
            errors.append({"entry_id": entry.id, "error": str(e)})
    await session.commit()
    return {"total": len(entries), "indexed": indexed, "errors": errors}


def _vectorize_entry(entry: KnowledgeEntry):
    if not entry.content.strip():
        return
    chunks = DocumentService.chunk_document(entry.content)
    metadatas = [
        {
            "entry_id": str(entry.id),
            "chunk_index": i,
            "total_chunks": len(chunks),
            "source": entry.source,
            "category": entry.category,
        }
        for i in range(len(chunks))
    ]
    RAGService.embed_and_store(chunks, metadatas, title=entry.title)

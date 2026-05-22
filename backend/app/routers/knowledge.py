import asyncio
import logging
import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import MAX_UPLOAD_SIZE_MB, UPLOAD_DIR, escape_like
from app.database.models import KnowledgeEntry
from app.database.session import get_session
from app.schemas.knowledge import (
    KnowledgeEntryCreate,
    KnowledgeEntryResponse,
    KnowledgeEntryUpdate,
    WechatImportRequest,
)
from app.services.document_service import DocumentService
from app.services.rag_service import RAGService
from app.utils.auth import get_current_user, require_admin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


# ============================================================
# CRUD endpoints
# ============================================================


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
        filter_cat = KnowledgeEntry.category.like(f"%{escape_like(category)}%", escape="\\")
        query = query.where(filter_cat)
        count_query = count_query.where(filter_cat)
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
        logger.warning("Vectorization failed for entry %s: %s", entry.id, e)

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
        await asyncio.to_thread(RAGService.delete_entry_vectors, entry.id)
        await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        logger.warning("Re-vectorization failed for entry %s: %s", entry.id, e)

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

    try:
        deleted_vectors = await asyncio.to_thread(
            RAGService.delete_entry_vectors, entry_id
        )
    except Exception as e:
        logger.exception("Failed to delete vectors for knowledge entry %s", entry_id)
        raise HTTPException(
            status_code=500, detail=f"Failed to delete vectors: {e}"
        ) from e

    await session.delete(entry)
    await session.commit()
    return {"deleted": True, "deleted_vectors": deleted_vectors}


# ============================================================
# PDF upload — unified pipeline
# ============================================================


@router.post("/upload-pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    category: str = Form("general"),
    refine: bool = Form(True),
    refine_provider: str = Form("ollama"),
    deepseek_api_key: str = Form(""),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    # --- Validate ---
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

    # --- Save file ---
    import aiofiles

    safe_filename = f"{uuid.uuid4().hex}_{os.path.basename(file.filename)}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    # --- Create placeholder entry ---
    title = file.filename.replace(".pdf", "")
    entry = KnowledgeEntry(
        title=title,
        content="",
        category=category,
        source="pdf",
        is_vectorized=False,
        status="processing",
        vectorization_version=1,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    entry_id = entry.id

    # --- Launch background task ---
    from app.main import track_background_task

    track_background_task(
        _process_pdf_task(
            entry_id,
            file_path,
            title,
            category,
            refine,
            refine_provider,
            deepseek_api_key,
        )
    )

    return {"entry_id": entry_id, "status": "processing", "refined": refine}


@router.get("/upload-pdf/{entry_id}/status")
async def get_pdf_status(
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
    return {
        "entry_id": entry_id,
        "status": entry.status,
        "is_vectorized": entry.is_vectorized,
    }


# ============================================================
# Background PDF processing — unified 5-step pipeline
# ============================================================


async def _process_pdf_task(
    entry_id: int,
    file_path: str,
    title: str,
    category: str,
    refine: bool,
    refine_provider: str,
    deepseek_api_key: str,
):
    """Unified PDF pipeline: extract → clean → refine → parse → embed.

    No chunking. Each knowledge entry gets one vector.
    On failure, marks the placeholder entry with status="failed".
    """
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    try:
        # Step 1: Extract text from PDF
        raw_text = await asyncio.to_thread(
            DocumentService.extract_text_from_pdf, file_path
        )
        logger.info("Step 1: extracted %d chars from PDF", len(raw_text))

        # Step 2: Clean text
        cleaned_text = await asyncio.to_thread(DocumentService.clean_text, raw_text)
        logger.info(
            "Step 2: cleaned text (%d → %d chars)", len(raw_text), len(cleaned_text)
        )

        if not refine:
            # No refinement: store cleaned text as single entry, embed as one vector
            async with bg_session_factory() as bg_session:
                result = await bg_session.execute(
                    select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                )
                entry = result.scalar_one_or_none()
                if entry:
                    entry.content = cleaned_text
                    await bg_session.commit()

                await asyncio.to_thread(
                    RAGService.embed_one_entry,
                    entry_id,
                    cleaned_text,
                    title,
                    category,
                    "knowledge_entries",
                    "pdf",
                )
                if entry:
                    entry.is_vectorized = True
                    entry.status = "completed"
                    await bg_session.commit()
            logger.info("PDF %s processed (no refine): 1 entry, 1 vector", entry_id)
            return

        # Step 3: AI Refine (full text, no chunking)
        refined_text = await asyncio.to_thread(
            DocumentService.refine_document,
            cleaned_text,
            refine_provider,
            deepseek_api_key,
        )
        logger.info(
            "Step 3: refined text (%d → %d chars, provider=%s)",
            len(cleaned_text),
            len(refined_text),
            refine_provider,
        )

        # Step 4: Parse into structured entries
        entries = await asyncio.to_thread(
            DocumentService.parse_document_to_entries,
            refined_text,
            refine_provider,
            deepseek_api_key,
        )
        if not entries:
            # Fallback: treat the entire refined text as one entry
            entries = [{"title": title, "content": refined_text}]
        logger.info("Step 4: parsed %d entries", len(entries))

        # Step 5: Store entries + embed 1:1
        async with bg_session_factory() as bg_session:
            # Update placeholder into the first entry (or mark completed if only one)
            result = await bg_session.execute(
                select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
            )
            placeholder = result.scalar_one_or_none()

            for i, ed in enumerate(entries):
                if i == 0 and placeholder is not None:
                    # Reuse placeholder for first entry
                    placeholder.title = ed["title"]
                    placeholder.content = ed["content"]
                    placeholder.category = category
                    placeholder.source = "pdf"
                    placeholder.vectorization_version = 1
                    placeholder.status = "completed"
                    target_entry = placeholder
                else:
                    target_entry = KnowledgeEntry(
                        title=ed["title"],
                        content=ed["content"],
                        category=category,
                        source="pdf",
                        vectorization_version=1,
                        status="completed",
                    )
                    bg_session.add(target_entry)

                await bg_session.flush()

                await asyncio.to_thread(
                    RAGService.embed_one_entry,
                    target_entry.id,
                    ed["content"],
                    ed["title"],
                    category,
                    "knowledge_entries",
                    target_entry.source or "pdf",
                )
                target_entry.is_vectorized = True

            await bg_session.commit()

        logger.info(
            "PDF %s processed: %d entries created, %d vectors stored",
            entry_id,
            len(entries),
            len(entries),
        )

    except Exception:
        logger.exception("PDF processing failed for entry %s", entry_id)
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(
                select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
            )
            placeholder = result.scalar_one_or_none()
            if placeholder:
                placeholder.status = "failed"
                placeholder.content = "处理失败：请重新上传或联系管理员检查日志。"
                await bg_session.commit()
    finally:
        # Clean up uploaded file
        import contextlib

        with contextlib.suppress(OSError):
            os.remove(file_path)


# ============================================================
# WeChat import
# ============================================================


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


# ============================================================
# Reindex endpoints
# ============================================================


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
        await asyncio.to_thread(RAGService.delete_entry_vectors, entry_id)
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
    upgrade: bool = False,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(KnowledgeEntry))
    entries = result.scalars().all()
    cleared = await asyncio.to_thread(
        RAGService.clear_collection_vectors, "knowledge_entries"
    )
    indexed = 0
    errors = []
    for entry in entries:
        try:
            await asyncio.to_thread(_vectorize_entry, entry)
            if upgrade:
                entry.vectorization_version = 1
            entry.is_vectorized = True
            indexed += 1
        except Exception as e:
            errors.append({"entry_id": entry.id, "error": str(e)})
    await session.commit()
    return {
        "total": len(entries),
        "indexed": indexed,
        "errors": errors,
        "cleared": cleared,
    }


# ============================================================
# Internal: vectorize a single entry (old + new format)
# ============================================================


def _vectorize_entry(entry: KnowledgeEntry):
    """Embed a knowledge entry. Supports old (chunked) and new (single-vector) formats."""
    if not entry.content.strip():
        return

    version = getattr(entry, "vectorization_version", 0)

    if version >= 1:
        # New format: 1 entry = 1 vector — no chunking
        RAGService.embed_one_entry(
            entry.id,
            entry.content,
            entry.title,
            entry.category,
            "knowledge_entries",
            entry.source or "manual",
        )
    else:
        # Legacy format: chunk then embed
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

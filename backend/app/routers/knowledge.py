import asyncio
import contextlib
import logging
import os
import re
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    MAX_UPLOAD_SIZE_MB,
    REFINE_PROVIDER,
    UPLOAD_DIR,
    VECTORIZATION_VERSION_CURRENT,
)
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
from app.utils.auth import get_current_user, get_optional_user, require_admin
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


# ============================================================
# CRUD endpoints
# ============================================================


@router.get("")
async def list_entries(
    # Bounded: without these, `size=-1` reached SQLAlchemy as `LIMIT -1`, which
    # SQLite treats as "no limit" and returned the whole table (every row carrying
    # the full PDF/WeChat `content`). Sibling endpoints were already bounded.
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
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

    query = query.order_by(KnowledgeEntry.updated_at.desc()).offset((page - 1) * size).limit(size)
    result = await session.execute(query)
    entries = result.scalars().all()

    return {
        "items": [KnowledgeEntryResponse.model_validate(e) for e in entries],
        "total": total,
        "page": page,
    }


@router.get("/{entry_id}", response_model=KnowledgeEntryResponse)
async def get_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """读取单条知识库来源，供对话引用链接查看原文。"""
    entry = await session.get(KnowledgeEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Knowledge entry not found")
    return KnowledgeEntryResponse.model_validate(entry)


@router.post("", response_model=KnowledgeEntryResponse, status_code=201)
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
        # Record the vector format up front so a later reindex does not have to
        # guess (entries created here used to default to 0 = legacy chunked).
        vectorization_version=VECTORIZATION_VERSION_CURRENT,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    try:
        written = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        # Creation succeeded, indexing did not. Say so honestly instead of
        # reporting is_vectorized=True with no vectors.
        logger.warning("Vectorization failed for entry %s: %s", entry.id, e)
        entry.is_vectorized = False
        await session.commit()
        # The commit expires the instance (updated_at is maintained by the DB),
        # so re-load it before serialising — otherwise pydantic triggers a lazy
        # load outside the async greenlet and raises MissingGreenlet.
        await session.refresh(entry)
        return KnowledgeEntryResponse.model_validate(entry)

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)
    return KnowledgeEntryResponse.model_validate(entry)


@router.put("/{entry_id}", response_model=KnowledgeEntryResponse)
async def update_entry(
    entry_id: int,
    body: KnowledgeEntryUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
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
        # replace_entry_vectors embeds before deleting, so a failure here keeps
        # the previously indexed vectors rather than silently removing the entry
        # from search while the API returned 200.
        written = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        logger.warning("Re-vectorization failed for entry %s: %s", entry.id, e)
        raise HTTPException(
            status_code=500,
            detail=f"内容已保存，但重建向量索引失败：{e}。原有索引未被破坏，请稍后重试。",
        ) from e

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)
    return KnowledgeEntryResponse.model_validate(entry)


@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    try:
        deleted_vectors = await asyncio.to_thread(RAGService.delete_entry_vectors, entry_id)
    except Exception as e:
        logger.exception("Failed to delete vectors for knowledge entry %s", entry_id)
        raise HTTPException(status_code=500, detail=f"Failed to delete vectors: {e}") from e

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
    refine_provider: str = Form(""),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """Upload a PDF and process it in the background.

    ``refine_provider`` defaults to the server-side ``REFINE_PROVIDER`` setting;
    the DeepSeek API key is read from the environment, never from the request.
    """
    # --- Validate ---
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    # Read in chunks so an oversized upload is rejected early instead of being
    # fully buffered into memory first.
    max_bytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=400, detail=f"File exceeds {MAX_UPLOAD_SIZE_MB}MB limit")
        chunks.append(chunk)
    content = b"".join(chunks)

    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="File does not appear to be a valid PDF")

    # --- Save file ---
    import aiofiles

    # Sanitise the client-supplied name: it is stored in `title` and used in the
    # on-disk filename. os.path.basename already defeats traversal, but strip
    # control characters and cap the length too.
    raw_name = os.path.basename(file.filename or "upload.pdf")
    raw_name = re.sub(r"[\x00-\x1f\x7f]", "", raw_name)[:120]
    safe_filename = f"{uuid.uuid4().hex}_{raw_name}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    # --- Create placeholder entry + launch the background task ---
    # From here on, any failure must clean up BOTH the saved file and the
    # placeholder row. Previously nothing did: a failure between the write above
    # and the task launch leaked the upload and left a permanent
    # status='processing' row that the client could never address (it never
    # received the entry_id).
    from app.main import track_background_task

    title = raw_name.replace(".pdf", "")
    entry_id: int | None = None
    try:
        entry = KnowledgeEntry(
            title=title,
            content="",
            category=category,
            source="pdf",
            is_vectorized=False,
            status="processing",
            vectorization_version=VECTORIZATION_VERSION_CURRENT,
        )
        session.add(entry)
        await session.commit()
        await session.refresh(entry)
        entry_id = entry.id

        track_background_task(
            _process_pdf_task(
                entry_id,
                file_path,
                title,
                category,
                refine,
                refine_provider,
            )
        )
    except Exception as e:
        # Roll back the half-applied upload: drop the saved file and the
        # placeholder row so nothing is leaked and no unreachable
        # status='processing' entry is left behind.
        with contextlib.suppress(OSError):
            os.remove(file_path)
        if entry_id is not None:
            with contextlib.suppress(Exception):
                await session.rollback()
                stale = await session.get(KnowledgeEntry, entry_id)
                if stale is not None:
                    await session.delete(stale)
                    await session.commit()
        logger.exception("PDF upload failed before processing could start")
        raise HTTPException(status_code=500, detail=f"上传处理失败：{e}") from e

    return {"entry_id": entry_id, "status": "processing", "refined": refine}


@router.get("/upload-pdf/{entry_id}/status")
async def get_pdf_status(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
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
):
    """Unified PDF pipeline: extract → clean → refine → parse → embed.

    No chunking. Each knowledge entry gets one vector.
    On failure, marks the placeholder entry with status="failed".
    """
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    refine_provider = refine_provider or REFINE_PROVIDER

    try:
        # Step 1: Extract text from PDF
        raw_text = await asyncio.to_thread(DocumentService.extract_text_from_pdf, file_path)
        logger.info("Step 1: extracted %d chars from PDF", len(raw_text))

        # Step 2: Clean text
        cleaned_text = await asyncio.to_thread(DocumentService.clean_text, raw_text)
        logger.info("Step 2: cleaned text (%d → %d chars)", len(raw_text), len(cleaned_text))

        if not refine:
            # No refinement: store cleaned text as a single entry with one vector.
            async with bg_session_factory() as bg_session:
                result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
                entry = result.scalar_one_or_none()
                if entry:
                    entry.content = cleaned_text
                    entry.vectorization_version = VECTORIZATION_VERSION_CURRENT
                    # Commit BEFORE embedding: holding the SQLite write lock across
                    # an Ollama round-trip blocks every other writer.
                    await bg_session.commit()

            try:
                written = await asyncio.to_thread(
                    RAGService.replace_entry_vectors,
                    entry_id=entry_id,
                    content=cleaned_text,
                    title=title,
                    category=category,
                    source="pdf",
                    collection_name="knowledge_entries",
                    chunked=False,
                )
            except Exception:
                logger.exception("Embedding failed for PDF entry %s", entry_id)
                written = 0

            async with bg_session_factory() as bg_session:
                entry = await bg_session.get(KnowledgeEntry, entry_id)
                if entry:
                    entry.is_vectorized = written > 0
                    entry.status = "completed"
                    await bg_session.commit()
            logger.info("PDF %s processed (no refine): 1 entry, %d vector(s)", entry_id, written)
            return

        # Step 3: AI Refine (full text, no chunking)
        refined_text = await asyncio.to_thread(
            DocumentService.refine_document,
            cleaned_text,
            refine_provider,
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
        )
        if not entries:
            # Fallback: treat the entire refined text as one entry
            entries = [{"title": title, "content": refined_text}]
        logger.info("Step 4: parsed %d entries", len(entries))

        # Step 5: write every row FIRST, then embed with no transaction open.
        #
        # This loop used to flush and embed alternately inside a single open write
        # transaction, so the SQLite write lock was held across every Ollama
        # round-trip. A PDF yielding N entries held the lock for N network calls,
        # and any concurrent writer (e.g. another user sending a chat message)
        # failed with "database is locked" — measured at ~5.5s against the default
        # 5s busy timeout.
        targets: list[tuple[int, str, str]] = []
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()

            for i, ed in enumerate(entries):
                if i == 0 and placeholder is not None:
                    # Reuse the placeholder for the first entry.
                    placeholder.title = ed["title"]
                    placeholder.content = ed["content"]
                    placeholder.category = category
                    placeholder.source = "pdf"
                    placeholder.vectorization_version = VECTORIZATION_VERSION_CURRENT
                    placeholder.status = "completed"
                    target_entry = placeholder
                else:
                    target_entry = KnowledgeEntry(
                        title=ed["title"],
                        content=ed["content"],
                        category=category,
                        source="pdf",
                        vectorization_version=VECTORIZATION_VERSION_CURRENT,
                        status="completed",
                    )
                    bg_session.add(target_entry)

                await bg_session.flush()
                targets.append((target_entry.id, ed["title"], ed["content"]))

            # Release the write lock before any embedding starts.
            await bg_session.commit()

        # Embed each entry outside a transaction, then record the result briefly.
        embedded = 0
        for target_id, target_title, target_content in targets:
            try:
                written = await asyncio.to_thread(
                    RAGService.replace_entry_vectors,
                    entry_id=target_id,
                    content=target_content,
                    title=target_title,
                    category=category,
                    source="pdf",
                    collection_name="knowledge_entries",
                    chunked=False,
                )
            except Exception:
                logger.exception("Embedding failed for PDF entry %s", target_id)
                written = 0
            if written:
                embedded += 1

            async with bg_session_factory() as bg_session:
                row = await bg_session.get(KnowledgeEntry, target_id)
                if row is not None:
                    # Honest: an entry whose embed failed is not "vectorized".
                    row.is_vectorized = written > 0
                    await bg_session.commit()

        logger.info(
            "PDF %s processed: %d entries created, %d indexed",
            entry_id,
            len(entries),
            embedded,
        )

    except Exception:
        logger.exception("PDF processing failed for entry %s", entry_id)
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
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
        vectorization_version=VECTORIZATION_VERSION_CURRENT,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    try:
        # Embed BEFORE reporting success. Previously the row was committed first
        # and the embed call was unguarded, so a failure returned 500 while the
        # entry stayed visible in the knowledge list permanently unindexed.
        written = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        logger.warning("WeChat import embedding failed for entry %s: %s", entry.id, e)
        raise HTTPException(
            status_code=500,
            detail=(
                f"内容已保存为条目 {entry.id}，但建立向量索引失败：{e}。"
                "条目当前不会被检索到，请稍后使用“重建索引”重试。"
            ),
        ) from e

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)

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
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    try:
        written = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        raise HTTPException(status_code=500, detail=f"Reindex failed (embed): {e}") from e

    entry.is_vectorized = written > 0
    await session.commit()
    if written == 0:
        raise HTTPException(
            status_code=422,
            detail="该条目内容为空，没有可索引的内容（is_vectorized 保持为 false）",
        )
    return {"entry_id": entry_id, "status": "indexed", "vectors": written}


@router.post("/reindex-all")
async def reindex_all(
    upgrade: bool = False,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """Rebuild the whole knowledge collection.

    Each entry is rebuilt through ``replace_entry_vectors``, which embeds *before*
    deleting that entry's old vectors. The collection is no longer cleared up
    front, so a failing embedding backend can no longer wipe the entire index and
    still return 200.

    A non-2xx status is returned when nothing could be indexed; a partial success
    returns 200 with an explicit ``failed`` count and per-entry errors, so a caller
    cannot mistake it for a clean run.
    """
    result = await session.execute(select(KnowledgeEntry))
    entries = result.scalars().all()

    indexed = 0
    skipped: list[int] = []
    errors: list[dict] = []

    for entry in entries:
        try:
            written = await asyncio.to_thread(_vectorize_entry, entry, upgrade=upgrade)
        except Exception as e:
            errors.append({"entry_id": entry.id, "error": str(e)})
            continue
        if written == 0:
            skipped.append(entry.id)
            entry.is_vectorized = False
            continue
        entry.is_vectorized = True
        indexed += 1

    await session.commit()

    if indexed == 0 and entries:
        raise HTTPException(
            status_code=503,
            detail=(
                f"全部 {len(entries)} 个条目都未能建立索引（{len(errors)} 个错误），"
                "原有索引保持不变。请确认 Ollama 与 bge-m3 可用后重试。"
            ),
        )

    return {
        "total": len(entries),
        "indexed": indexed,
        "skipped_empty": skipped,
        "errors": errors,
        "failed": len(errors),
        "upgraded_to_version": VECTORIZATION_VERSION_CURRENT if upgrade else None,
    }


# ============================================================
# Internal: vectorize a single entry (old + new format)
# ============================================================


def _vectorize_entry(entry: KnowledgeEntry, *, upgrade: bool = False) -> int:
    """(Re)index one entry. Returns the number of vectors written.

    Returns 0 when there is nothing to index (empty content), so callers can tell
    "skipped" apart from "indexed" instead of reporting success for both — the
    previous version returned None and every caller then set
    ``is_vectorized = True`` regardless.

    ``upgrade=True`` forces the current single-vector format and records it on the
    entry; the version is written here (not by the caller afterwards) so a row can
    never claim a format its vectors do not have.

    Embedding happens inside :meth:`RAGService.replace_entry_vectors`, which
    computes embeddings before deleting, so a failure leaves the old index intact.
    """
    version = VECTORIZATION_VERSION_CURRENT if upgrade else getattr(entry, "vectorization_version", 0)
    # Version 0 rows hold legacy chunked vectors; version 1+ is one vector per entry.
    chunked = version < VECTORIZATION_VERSION_CURRENT

    written = RAGService.replace_entry_vectors(
        entry_id=entry.id,
        content=entry.content,
        title=entry.title or "",
        category=entry.category or "general",
        source=entry.source or "manual",
        collection_name="knowledge_entries",
        chunked=chunked,
    )

    if written and upgrade:
        entry.vectorization_version = VECTORIZATION_VERSION_CURRENT
    return written

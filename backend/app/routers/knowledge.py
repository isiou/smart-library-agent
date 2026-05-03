import os

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import UPLOAD_DIR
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

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


@router.get("")
async def list_entries(
    page: int = 1,
    size: int = 20,
    category: str = "",
    source: str = "",
    session: AsyncSession = Depends(get_session),
):
    query = select(KnowledgeEntry)
    count_query = select(func.count(KnowledgeEntry.id))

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


@router.post("", response_model=KnowledgeEntryResponse)
async def create_entry(body: KnowledgeEntryCreate, session: AsyncSession = Depends(get_session)):
    entry = KnowledgeEntry(
        title=body.title,
        content=body.content,
        category=body.category,
        source=body.source,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    _vectorize_entry(entry)

    return KnowledgeEntryResponse.model_validate(entry)


@router.put("/{entry_id}", response_model=KnowledgeEntryResponse)
async def update_entry(
    entry_id: int,
    body: KnowledgeEntryUpdate,
    session: AsyncSession = Depends(get_session),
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

    # re-vectorize after update
    RAGService.delete_from_collection(entry.id)
    _vectorize_entry(entry)

    return KnowledgeEntryResponse.model_validate(entry)


@router.delete("/{entry_id}")
async def delete_entry(entry_id: int, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    RAGService.delete_from_collection(entry_id)
    await session.delete(entry)
    await session.commit()
    return {"deleted": True}


@router.post("/upload-pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    category: str = Form("general"),
    session: AsyncSession = Depends(get_session),
):
    if not file.filename.endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    import aiofiles

    file_path = os.path.join(UPLOAD_DIR, file.filename)
    async with aiofiles.open(file_path, "wb") as f:
        content = await file.read()
        await f.write(content)

    text = DocumentService.extract_text_from_pdf(file_path)
    chunks = DocumentService.chunk_document(text)

    entry = KnowledgeEntry(
        title=file.filename.replace(".pdf", ""),
        content=text,
        category=category,
        source="pdf",
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    metadatas = [
        {
            "entry_id": str(entry.id),
            "chunk_index": i,
            "total_chunks": len(chunks),
            "source": "pdf",
            "category": category,
        }
        for i in range(len(chunks))
    ]
    RAGService.embed_and_store(chunks, metadatas, title=entry.title)

    entry.is_vectorized = True
    await session.commit()

    return {"entry_id": entry.id, "chunks_count": len(chunks)}


@router.post("/import-wechat")
async def import_wechat(
    body: WechatImportRequest,
    session: AsyncSession = Depends(get_session),
):
    if body.url:
        text = DocumentService.scrape_wechat_url(body.url)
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

    chunks = DocumentService.chunk_document(text)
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
    RAGService.embed_and_store(chunks, metadatas, title=entry.title)

    entry.is_vectorized = True
    await session.commit()

    return KnowledgeEntryResponse.model_validate(entry)


@router.post("/{entry_id}/reindex")
async def reindex_entry(entry_id: int, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    RAGService.delete_from_collection(entry_id)
    _vectorize_entry(entry)
    entry.is_vectorized = True
    await session.commit()
    return {"entry_id": entry_id, "status": "indexed"}


@router.post("/reindex-all")
async def reindex_all(session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(KnowledgeEntry))
    entries = result.scalars().all()
    indexed = 0
    for entry in entries:
        try:
            RAGService.delete_from_collection(entry.id)
            _vectorize_entry(entry)
            entry.is_vectorized = True
            indexed += 1
        except Exception as e:
            print(f"Reindex failed for {entry.id}: {e}")
    await session.commit()
    return {"total": len(entries), "indexed": indexed}


def _vectorize_entry(entry: KnowledgeEntry):
    if not entry.content.strip():
        return
    try:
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
    except Exception as e:
        print(f"Vectorization failed for entry {entry.id}: {e}")

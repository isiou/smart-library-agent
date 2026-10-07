"""知识库端点：条目的增删改查、PDF 上传处理流水线与向量重建。"""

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
# 条目增删改查
# ============================================================


@router.get("")
async def list_entries(
    # 必须有上界：否则 `size=-1` 会以 `LIMIT -1` 传到 SQLAlchemy，而 SQLite 把
    # 它当成「不限量」，整张表连同每行的 PDF/公众号全文 `content` 一起返回。
    # 同类端点早已加上界，这里曾经没有。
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
        # 建条目时就把向量格式写清楚，后续重建索引不必猜
        # （这里创建的条目曾经默认 0 = 旧的分块格式）。
        vectorization_version=VECTORIZATION_VERSION_CURRENT,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    try:
        written = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        # 条目建好了，索引没建成。如实报告，不能在没有向量的情况下报
        # is_vectorized=True。
        logger.warning("Vectorization failed for entry %s: %s", entry.id, e)
        entry.is_vectorized = False
        await session.commit()
        # `updated_at` 由库里的 `onupdate=func.now()` 维护，提交后 SQLAlchemy 无法
        # 预知该值，属性因此过期；序列化前重新加载，否则 pydantic 会在 async
        # greenlet 之外触发懒加载并抛 MissingGreenlet。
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
        # replace_entry_vectors 先算嵌入再删旧向量，所以这里失败时原有向量分毫未动，
        # 不会出现「条目从检索中消失，而 API 返回 200」。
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
# PDF 上传 —— 统一流水线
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
    """上传 PDF 并转入后台处理。

    ``refine_provider`` 默认取服务端的 ``REFINE_PROVIDER``；DeepSeek API key 只从
    环境变量读，绝不从请求里取。
    """
    # --- 校验 ---
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    # 分块读取：超限的上传要尽早拒绝，而不是先整个读进内存。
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

    # --- 保存文件 ---
    import aiofiles

    # 清洗客户端传来的文件名：它既写进 `title`，也用于磁盘上的文件名。
    # os.path.basename 已经能挡住目录穿越，这里再剥掉控制字符并限制长度。
    raw_name = os.path.basename(file.filename or "upload.pdf")
    raw_name = re.sub(r"[\x00-\x1f\x7f]", "", raw_name)[:120]
    safe_filename = f"{uuid.uuid4().hex}_{raw_name}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    # --- 建占位条目 + 启动后台任务 ---
    # 从这里开始，任何失败都要同时清理保存的文件与占位行。此前两者都不清理：
    # 在上面这次写入与任务启动之间出错，会漏下已上传的文件，并留下一条永远
    # status='processing' 的行 —— 客户端拿不到 entry_id，也就永远查不到它。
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
        # 回滚这次只做了一半的上传：删掉已保存的文件与占位行，
        # 既不漏文件，也不留下查不到的 status='processing' 条目。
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
# 后台 PDF 处理 —— 统一的五步流水线
# ============================================================


async def _process_pdf_task(
    entry_id: int,
    file_path: str,
    title: str,
    category: str,
    refine: bool,
    refine_provider: str,
):
    """统一的 PDF 流水线：提取 → 清洗 → 整理 → 解析 → 嵌入。

    不分块，每条知识条目对应一个向量。失败时把占位条目标为 status="failed"。
    """
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    refine_provider = refine_provider or REFINE_PROVIDER

    try:
        # 步骤 1：从 PDF 提取文本
        raw_text = await asyncio.to_thread(DocumentService.extract_text_from_pdf, file_path)
        logger.info("Step 1: extracted %d chars from PDF", len(raw_text))

        # 步骤 2：清洗文本
        cleaned_text = await asyncio.to_thread(DocumentService.clean_text, raw_text)
        logger.info("Step 2: cleaned text (%d → %d chars)", len(raw_text), len(cleaned_text))

        if not refine:
            # 不整理：清洗后的文本作为一个条目、一个向量入库。
            async with bg_session_factory() as bg_session:
                result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
                entry = result.scalar_one_or_none()
                if entry:
                    entry.content = cleaned_text
                    entry.vectorization_version = VECTORIZATION_VERSION_CURRENT
                    # 先提交再嵌入：把 SQLite 写锁跨在一次 Ollama 往返上，
                    # 会阻塞所有其他写者。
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

        # 步骤 3：AI 整理（全文，不分块）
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

        # 步骤 4：解析成结构化条目
        entries = await asyncio.to_thread(
            DocumentService.parse_document_to_entries,
            refined_text,
            refine_provider,
        )
        if not entries:
            # 兜底：把整理后的全文当作一个条目
            entries = [{"title": title, "content": refined_text}]
        logger.info("Step 4: parsed %d entries", len(entries))

        # 步骤 5：先把所有行写完，再在没有打开事务的情况下嵌入。
        #
        # 这个循环曾经在同一个打开的写事务里交替 flush 和嵌入，于是 SQLite 写锁被
        # 跨在每一次 Ollama 往返上：一个产出 N 条目的 PDF 会把锁按住 N 次网络调用，
        # 任何并发写入（例如另一个用户发一条对话消息）都报 "database is locked" ——
        # 实测约 5.5 秒，已经超过默认的 5 秒 busy timeout。
        targets: list[tuple[int, str, str]] = []
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()

            for i, ed in enumerate(entries):
                if i == 0 and placeholder is not None:
                    # 第一条复用占位条目。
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

            # 在任何嵌入开始之前释放写锁。
            await bg_session.commit()

        # 逐条在事务之外嵌入，只短暂回写结果。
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
                    # 如实记录：嵌入失败的条目不叫「已向量化」。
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
        # 清理已上传的文件
        import contextlib

        with contextlib.suppress(OSError):
            os.remove(file_path)


# ============================================================
# 公众号导入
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
        # 先嵌入再报成功。此前是先提交行、嵌入不设保护，于是嵌入失败会返回 500，
        # 而条目仍留在知识库列表里、永远没有索引。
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
# 重建索引端点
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
    """重建整个知识 collection。

    每条都走 ``replace_entry_vectors``，它**先算嵌入再删该条目的旧向量**。集合不再
    在开头被清空，所以嵌入后端故障时既不会毁掉整个索引，也不可能照样返回 200。

    一条都索引不了时返回非 2xx；部分成功返回 200，但带上明确的 ``failed`` 计数与逐条
    错误，调用方不会把它误当成一次干净的重建。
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
# 内部：向量化单条条目（新旧两种格式）
# ============================================================


def _vectorize_entry(entry: KnowledgeEntry, *, upgrade: bool = False) -> int:
    """（重新）索引一条条目，返回写入的向量数。

    无可索引内容（正文为空）时返回 0，调用方才能把「跳过」与「已索引」分开 ——
    而不是两者都报成功：旧版本返回 None，于是每个调用方都无条件把
    ``is_vectorized`` 置为 True。

    ``upgrade=True`` 强制使用当前的单向量格式并记到条目上；版本号在这里写入
    （不是由调用方事后补写），这样一行永远不会声称自己是它并非的格式。

    嵌入发生在 :meth:`RAGService.replace_entry_vectors` 内部，它先算嵌入再删除，
    因此失败时旧索引保持完整。
    """
    version = VECTORIZATION_VERSION_CURRENT if upgrade else getattr(entry, "vectorization_version", 0)
    # 版本 0 的行存的是遗留的分块向量；版本 1 及以上是每条一个向量。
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

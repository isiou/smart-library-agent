"""知识库端点：条目的增删改查、PDF 上传处理流水线与向量重建。"""

import asyncio
import contextlib
import logging
import os
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    DEEPSEEK_API_KEY,
    KNOWLEDGE_OCR_PROVIDER,
    MAX_UPLOAD_SIZE_MB,
    REFINE_PROVIDER,
    UPLOAD_DIR,
    VECTORIZATION_VERSION_CURRENT,
)
from app.database.models import KnowledgeEntry
from app.database.session import async_session, get_session
from app.schemas.knowledge import (
    CATEGORY_ALIASES,
    SOURCE_ALIASES,
    KnowledgeEntryCreate,
    KnowledgeEntryResponse,
    KnowledgeEntryUpdate,
    KnowledgeListOut,
    KnowledgeStatsOut,
    WechatImportRequest,
    normalize_knowledge_category,
    normalize_knowledge_source,
)
from app.services.attachment_service import MAX_PDF_PAGES
from app.services.deepseek import ocr
from app.services.document_service import DocumentService
from app.services.knowledge_vector_service import vectorize_entry as _vectorize_entry
from app.services.rag_service import RAGService
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import require_admin
from app.utils.executors import run_llm
from app.utils.model_errors import is_model_unavailable_error
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])

_STALE_PDF_MESSAGE = "处理失败：服务重启前未能完成，请重新上传。"
_INDEX_WARNING = "语义索引暂未建立：内容已保存，请稍后在管理页重建索引。"
# “重建全部”按批取整行的大小。特藏重建同款分批（special_collection_service.reindex_items）。
_REINDEX_BATCH_SIZE = 50


def _index_error_category(exc: BaseException) -> str:
    """把向量化异常折算成响应体里的短类别文案。"""
    if is_model_unavailable_error(exc):
        # Ollama 连不上、超时或返回错误响应，最终都落到这几类。
        return "嵌入服务不可用"
    return "向量库写入失败"


def _entry_response(entry: KnowledgeEntry, *, index_warning: str | None = None) -> KnowledgeEntryResponse:
    """构造条目响应并附加索引提示。"""
    payload = KnowledgeEntryResponse.model_validate(entry)
    payload.index_warning = index_warning
    return payload


async def _vectorize_and_mark(
    session: AsyncSession,
    entry: KnowledgeEntry,
    log_message: str,
) -> KnowledgeEntryResponse | None:
    """建/改条目后的统一收尾：成功回写 is_vectorized，失败返回带 warning 的响应。"""
    try:
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception:
        logger.warning(log_message, entry.id, exc_info=True)
        entry.is_vectorized = False
        await session.commit()
        await session.refresh(entry)
        return _entry_response(entry, index_warning=_INDEX_WARNING)
    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)
    return None


async def recover_stale_pdf_entries() -> int:
    """启动时把上次进程遗留的 processing 条目标为 failed。"""
    async with async_session() as session:
        rows = (
            (await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.status == "processing")))
            .scalars()
            .all()
        )
        if not rows:
            return 0
        for entry in rows:
            entry.status = "failed"
            if not (entry.content or "").strip():
                entry.content = _STALE_PDF_MESSAGE
        await session.commit()
        return len(rows)


# 条目增删改查


@router.get("", response_model=KnowledgeListOut)
async def list_entries(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    q: str = "",
    category: str = "",
    source: str = "",
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """知识库条目分页列表，仅管理员。

    Args:
        page: 页码，从 1 开始
        size: 每页条数
        q: 检索词
        category: 分类名
        source: 来源标识
    """
    offset, limit = page_window(page, size)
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
        try:
            canonical = normalize_knowledge_category(category)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        # 旧数据里可能有英文代码或 `feq` 拼写；按中文分类筛选时一并匹配别名。
        aliases = [legacy for legacy, target in CATEGORY_ALIASES.items() if target == canonical]
        values = [canonical, *aliases]
        query = query.where(KnowledgeEntry.category.in_(values))
        count_query = count_query.where(KnowledgeEntry.category.in_(values))
    if source:
        try:
            canonical_source = normalize_knowledge_source(source)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        aliases = [legacy for legacy, target in SOURCE_ALIASES.items() if target == canonical_source]
        values = [canonical_source, *aliases]
        query = query.where(KnowledgeEntry.source.in_(values))
        count_query = count_query.where(KnowledgeEntry.source.in_(values))

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(KnowledgeEntry.updated_at.desc()).offset(offset).limit(limit)
    result = await session.execute(query)
    entries = result.scalars().all()

    return KnowledgeListOut(
        items=[KnowledgeEntryResponse.model_validate(e) for e in entries],
        total=total,
        page=page,
        size=size,
    )


@router.get("/stats", response_model=KnowledgeStatsOut)
async def knowledge_stats(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """知识库总览：条目总数、索引覆盖与分类数。"""
    total = (await session.scalar(select(func.count(KnowledgeEntry.id)))) or 0
    indexed = (
        await session.scalar(
            select(func.count(KnowledgeEntry.id)).where(KnowledgeEntry.is_vectorized.is_(True))
        )
    ) or 0
    categories = (
        await session.scalar(
            select(func.count(func.distinct(KnowledgeEntry.category))).where(
                KnowledgeEntry.category.is_not(None),
                KnowledgeEntry.category != "",
            )
        )
    ) or 0
    return KnowledgeStatsOut(
        total=int(total),
        indexed=int(indexed),
        unindexed=max(0, int(total) - int(indexed)),
        categories=int(categories),
    )


@router.get("/{entry_id}", response_model=KnowledgeEntryResponse)
async def get_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """读取单条知识库条目，仅管理员。"""
    entry = await session.get(KnowledgeEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    return KnowledgeEntryResponse.model_validate(entry)


@router.post("", response_model=KnowledgeEntryResponse, status_code=201)
async def create_entry(
    body: KnowledgeEntryCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """新建知识库条目并建立向量索引。"""
    entry = KnowledgeEntry(
        title=body.title,
        content=body.content,
        category=body.category,
        source=body.source,
        # 建条目时就把向量格式写清楚，后续重建索引不必猜版本。
        vectorization_version=VECTORIZATION_VERSION_CURRENT,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    audit("knowledge_create", actor_id=_admin.id, target=entry.id, request=request)

    await session.commit()

    warning = await _vectorize_and_mark(session, entry, "Vectorization failed for entry %s")
    if warning is not None:
        return warning
    return KnowledgeEntryResponse.model_validate(entry)


@router.put("/{entry_id}", response_model=KnowledgeEntryResponse)
async def update_entry(
    entry_id: int,
    body: KnowledgeEntryUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新知识库条目并重建向量。"""
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")

    if body.title is not None:
        entry.title = body.title
    if body.content is not None:
        entry.content = body.content
    if body.category is not None:
        entry.category = body.category

    await session.commit()
    await session.refresh(entry)
    audit("knowledge_update", actor_id=_admin.id, target=entry.id, request=request)

    await session.commit()

    # replace_entry_vectors 先算嵌入再删旧向量，失败时原有向量分毫未动。
    warning = await _vectorize_and_mark(session, entry, "Re-vectorization failed for entry %s")
    if warning is not None:
        return warning
    return KnowledgeEntryResponse.model_validate(entry)


@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除知识库条目及其向量。"""
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")

    entry.is_vectorized = False
    await session.commit()

    try:
        deleted_vectors = await asyncio.to_thread(RAGService.delete_entry_vectors, entry_id)
    except Exception as e:
        logger.exception("Failed to delete vectors for knowledge entry %s", entry_id)
        raise HTTPException(status_code=500, detail="删除语义索引失败，请稍后重试。") from e

    entry = await session.get(KnowledgeEntry, entry_id)
    if entry is not None:
        await session.delete(entry)
    await session.commit()
    audit("knowledge_delete", actor_id=_admin.id, target=entry_id, request=request)
    return {"deleted": True, "deleted_vectors": deleted_vectors}


# PDF 上传与统一流水线


def _ocr_track_enabled() -> bool:
    """判断本次部署是否会调用付费 OCR，双轨执行与配额计数共用这一个条件。"""
    return KNOWLEDGE_OCR_PROVIDER == "deepseek" and bool(DEEPSEEK_API_KEY)


@router.post("/upload-pdf")
async def upload_pdf(
    request: Request,
    file: UploadFile = File(...),
    category: str = Form("general"),
    refine: bool = Form(True),
    refine_provider: str = Form(""),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """上传 PDF 并转入后台处理。

    Args:
        refine_provider: 留空取服务端 `REFINE_PROVIDER`。
    """
    rate_limit.check(request, _admin, limit=rate_limit.READ_LIMIT, scope="upload")
    # OCR 与整理开关无关地总会执行，付费识别必须照样占用管理端 AI 配额。
    if refine or _ocr_track_enabled():
        rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        category = normalize_knowledge_category(category)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # 校验

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="仅支持 PDF 文件")

    # 分块读取：超限的上传要尽早拒绝，而不是先整个读进内存。
    max_bytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=400, detail=f"文件超过 {MAX_UPLOAD_SIZE_MB} MB 上限")
        chunks.append(chunk)
    content = b"".join(chunks)

    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="文件不是有效的 PDF")

    # 保存文件

    raw_name = os.path.basename(file.filename or "upload.pdf")
    raw_name = re.sub(r"[\x00-\x1f\x7f]", "", raw_name)[:120]
    safe_filename = f"{uuid.uuid4().hex}_{raw_name}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    await asyncio.to_thread(Path(file_path).write_bytes, content)

    try:
        page_count = await asyncio.to_thread(DocumentService.pdf_page_count, file_path)
    except Exception as exc:
        with contextlib.suppress(OSError):
            os.remove(file_path)
        raise HTTPException(status_code=400, detail="文件不是有效的 PDF，无法读取页数") from exc
    if page_count > MAX_PDF_PAGES:
        with contextlib.suppress(OSError):
            os.remove(file_path)
        raise HTTPException(status_code=413, detail=f"PDF 超过 {MAX_PDF_PAGES} 页上限")

    # 建占位条目并启动后台任务

    from app.services.task_tracker import track_background_task

    title = raw_name.replace(".pdf", "")
    entry_id: int | None = None
    try:
        entry = KnowledgeEntry(
            title=title,
            content="",
            category=category,
            source="PDF 文档导入",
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
        audit("knowledge_create", actor_id=_admin.id, target=entry_id, request=request)
    except Exception as e:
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
        raise HTTPException(status_code=500, detail="上传处理失败，请稍后重试。") from e

    return {"entry_id": entry_id, "status": "processing", "refined": refine}


@router.get("/upload-pdf/{entry_id}/status")
async def get_pdf_status(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询 PDF 处理进度。"""
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")
    return {
        "entry_id": entry_id,
        "status": entry.status,
        "is_vectorized": entry.is_vectorized,
    }


# 后台 PDF 处理与五步流水线


async def _process_pdf_task(
    entry_id: int,
    file_path: str,
    title: str,
    category: str,
    refine: bool,
    refine_provider: str,
):
    """统一的 PDF 流水线：提取、清洗、整理、解析与嵌入。"""
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    refine_provider = refine_provider or REFINE_PROVIDER

    async def _mark_failed() -> None:
        """把占位条目标为失败。"""
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()
            if placeholder:
                placeholder.status = "failed"
                placeholder.content = "处理失败：请重新上传或联系管理员检查日志。"
                await bg_session.commit()

    try:
        # 步骤 1：从 PDF 提取文本（deepseek 轨走 OCR，失败回退 pypdf）
        raw_text = None
        if _ocr_track_enabled():
            try:
                raw_text = await ocr.recognize_document(file_path)
                logger.info("Step 1: OCR recognized %d chars", len(raw_text))
            except ocr.OcrError as e:
                logger.warning("OCR 失败，回退 pypdf: %s", e)
        if raw_text is None:
            # 防御性传上页数上限，任务入口已拒绝超限文件
            raw_text = await asyncio.to_thread(
                DocumentService.extract_text_from_pdf, file_path, MAX_PDF_PAGES
            )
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
                    await bg_session.commit()

            try:
                written = await asyncio.to_thread(
                    RAGService.replace_entry_vectors,
                    entry_id=entry_id,
                    content=cleaned_text,
                    title=title,
                    category=category,
                    source="PDF 文档导入",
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
        refined_text = await run_llm(
            DocumentService.refine_document,
            cleaned_text,
            refine_provider,
            timeout=240,
        )
        logger.info(
            "Step 3: refined text (%d → %d chars, provider=%s)",
            len(cleaned_text),
            len(refined_text),
            refine_provider,
        )

        # 步骤 4：解析成结构化条目
        entries = await run_llm(
            DocumentService.parse_document_to_entries,
            refined_text,
            refine_provider,
            timeout=120,
        )
        if not entries:
            # 兜底：把整理后的全文当作一个条目
            entries = [{"title": title, "content": refined_text}]
        logger.info("Step 4: parsed %d entries", len(entries))

        # 步骤 5：先把所有行写完，再在没有打开事务的情况下嵌入。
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
                    placeholder.source = "PDF 文档导入"
                    placeholder.vectorization_version = VECTORIZATION_VERSION_CURRENT
                    placeholder.status = "completed"
                    target_entry = placeholder
                else:
                    target_entry = KnowledgeEntry(
                        title=ed["title"],
                        content=ed["content"],
                        category=category,
                        source="PDF 文档导入",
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
                    source="PDF 文档导入",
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

    except asyncio.CancelledError:
        logger.warning("PDF processing cancelled for entry %s", entry_id)
        with contextlib.suppress(Exception):
            await _mark_failed()
        raise
    except Exception:
        logger.exception("PDF processing failed for entry %s", entry_id)
        with contextlib.suppress(Exception):
            await _mark_failed()
    finally:
        # 清理已上传的文件
        with contextlib.suppress(OSError):
            os.remove(file_path)


# 公众号导入


@router.post("/import-wechat")
async def import_wechat(
    body: WechatImportRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """从公众号链接或粘贴正文导入知识条目。"""
    # 抓正文同样会出站并做整页解析，按上传同口径限流。
    rate_limit.check(request, _admin, limit=rate_limit.READ_LIMIT, scope="upload")
    if body.url:
        try:
            text = await asyncio.to_thread(DocumentService.scrape_wechat_url, body.url)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        title = body.title or "公众号文章"
        source = "公众号文章导入"
        source_url = body.url
    elif body.content:
        text = body.content
        title = body.title or "手动导入"
        source = "手动录入"
        source_url = None
    else:
        raise HTTPException(status_code=400, detail="请提供链接或正文")

    if source_url:
        existing = (
            await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.source_url == source_url))
        ).scalar_one_or_none()
        if existing:
            # 重复导入按幂等处理：返回已有条目，不再建第二条与第二份向量。
            logger.info("WeChat import skipped duplicate url: %s", source_url)
            return KnowledgeEntryResponse.model_validate(existing)

    entry = KnowledgeEntry(
        title=title,
        content=text,
        category="通用资料",
        source=source,
        source_url=source_url,
        vectorization_version=VECTORIZATION_VERSION_CURRENT,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    audit("knowledge_create", actor_id=_admin.id, target=entry.id, request=request)

    await session.commit()

    # 先嵌入再报成功：失败时条目仍留在列表里，必须同时标成未向量化。
    warning = await _vectorize_and_mark(session, entry, "WeChat import embedding failed for entry %s")
    if warning is not None:
        return warning
    return KnowledgeEntryResponse.model_validate(entry)


# 重建索引端点


@router.post("/{entry_id}/reindex")
async def reindex_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建单条知识条目的向量索引。"""
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")
    # 嵌入是网络调用；先结束读事务，失败回写时再开短事务。
    await session.commit()

    try:
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        logger.exception("Reindex failed for knowledge entry %s", entry.id)
        # 嵌入后端不可用属于「依赖不可用」，503 而不是 500；文案固定，不透传异常细节。
        raise HTTPException(status_code=503, detail="重建语义索引失败，请稍后重试。") from e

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
    """重建整个知识 collection，逐条安全替换、不清空集合。"""
    entry_ids = list((await session.execute(select(KnowledgeEntry.id))).scalars().all())
    total = len(entry_ids)

    indexed = 0
    skipped: list[int] = []
    errors: list[dict] = []

    for batch_start in range(0, total, _REINDEX_BATCH_SIZE):
        batch_ids = entry_ids[batch_start : batch_start + _REINDEX_BATCH_SIZE]
        batch_entries = (
            (await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id.in_(batch_ids))))
            .scalars()
            .all()
        )
        # 一次读事务不能跨每一条的嵌入；先结束，再逐条短事务回写。
        await session.commit()

        for entry in batch_entries:
            if session.in_transaction():
                await session.commit()
            try:
                written, version = await asyncio.to_thread(_vectorize_entry, entry, upgrade=upgrade)
            except Exception as e:
                # 原始异常只进日志；响应体里的 errors[] 只带短类别文案。
                logger.warning("Reindex-all failed for entry %s", entry.id, exc_info=True)
                errors.append({"entry_id": entry.id, "error": _index_error_category(e)})
                continue
            if written == 0:
                skipped.append(entry.id)
                entry.is_vectorized = False
                continue
            entry.is_vectorized = True
            entry.vectorization_version = version
            indexed += 1

        await session.commit()

    if indexed == 0 and total:
        raise HTTPException(
            status_code=503,
            detail=(
                f"全部 {total} 个条目都未能建立索引（{len(errors)} 个错误），"
                "原有索引保持不变。请确认 Ollama 与 bge-m3 可用后重试。"
            ),
        )

    return {
        "total": total,
        "indexed": indexed,
        "skipped_empty": skipped,
        "errors": errors,
        "failed": len(errors),
        "upgraded_to_version": VECTORIZATION_VERSION_CURRENT if upgrade else None,
    }

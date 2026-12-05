"""知识库条目管理与向量重建端点"""

import asyncio
import contextlib
import logging
import os
import re
import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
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
# 批量重建时按整行大小分批
_REINDEX_BATCH_SIZE = 50


def _index_error_category(exc: BaseException) -> str:
    """将向量化异常映射为短类别文案"""
    if is_model_unavailable_error(exc):
        # 上游连接超时与错误响应归入同一类别
        return "嵌入服务不可用"
    return "向量库写入失败"


def _entry_response(entry: KnowledgeEntry, *, index_warning: str | None = None) -> KnowledgeEntryResponse:
    """构造条目响应并附加索引提示"""
    payload = KnowledgeEntryResponse.model_validate(entry)
    payload.index_warning = index_warning
    return payload


async def _vectorize_and_mark(
    session: AsyncSession,
    entry: KnowledgeEntry,
    log_message: str,
) -> KnowledgeEntryResponse | None:
    """收尾条目写入并回写索引状态"""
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
    """标记遗留的未完成任务为失败

    Returns:
        整数结果
    """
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
    """分页查询知识库条目

    Args:
        page: 页码
        size: 每页条数
        q: 检索词
        category: 分类名
        source: 来源标识
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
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
        # 分类筛选同时匹配历史别名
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
    """查询知识库总览统计

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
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
    """读取单条知识库条目

    Args:
        entry_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
    """新建知识库条目

    Args:
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    entry = KnowledgeEntry(
        title=body.title,
        content=body.content,
        category=body.category,
        source=body.source,
        # 建条目时写清向量格式版本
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
    """更新知识库条目并重建向量

    Args:
        entry_id: 整数结果
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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

    # 替换向量失败时保留原向量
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
    """删除知识库条目及其向量

    Args:
        entry_id: 整数结果
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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


# PDF 上传与处理流水线


def _ocr_track_enabled() -> bool:
    """判断当前部署是否调用付费识别"""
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
    """上传 PDF 并转入后台处理

    Args:
        refine_provider: 整理模型提供方
        request: 请求参数
        file: 文件参数
        category: 文本结果
        refine: 布尔结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _admin, limit=rate_limit.READ_LIMIT, scope="upload")
    # 付费识别同样占用管理端配额
    if refine or _ocr_track_enabled():
        rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        category = normalize_knowledge_category(category)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # 校验

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="仅支持 PDF 文件")

    # 分块读取以尽早拒绝超限文件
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
    """查询 PDF 处理进度

    Args:
        entry_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")
    return {
        "entry_id": entry_id,
        "status": entry.status,
        "is_vectorized": entry.is_vectorized,
    }


# 后台 PDF 处理流水线


async def _process_pdf_task(
    entry_id: int,
    file_path: str,
    title: str,
    category: str,
    refine: bool,
    refine_provider: str,
):
    """执行统一的 PDF 处理流水线"""
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    refine_provider = refine_provider or REFINE_PROVIDER

    async def _mark_failed() -> None:
        """将占位条目标记为失败"""
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()
            if placeholder:
                placeholder.status = "failed"
                placeholder.content = "处理失败：请重新上传或联系管理员检查日志。"
                await bg_session.commit()

    try:
        # 步骤一：提取 PDF 文本
        raw_text = None
        if _ocr_track_enabled():
            try:
                raw_text = await ocr.recognize_document(file_path)
                logger.info("步骤一 OCR 识别 %d 字符", len(raw_text))
            except ocr.OcrError as e:
                logger.warning("OCR 失败，回退 pypdf: %s", e)
        if raw_text is None:
            # 防御性传入页数上限
            raw_text = await asyncio.to_thread(
                DocumentService.extract_text_from_pdf, file_path, MAX_PDF_PAGES
            )
            logger.info("步骤一从 PDF 提取 %d 字符", len(raw_text))

        # 步骤二：清洗文本
        cleaned_text = await asyncio.to_thread(DocumentService.clean_text, raw_text)
        logger.info("步骤二清洗文本（%d 至 %d 字符）", len(raw_text), len(cleaned_text))

        if not refine:
            # 不整理时整篇作为一个条目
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
            logger.info("PDF %s 处理完成（未整理）：1 条目，%d 向量", entry_id, written)
            return

        # 步骤三：AI 整理全文
        refined_text = await run_llm(
            DocumentService.refine_document,
            cleaned_text,
            refine_provider,
            timeout=240,
        )
        logger.info(
            "步骤三整理文本（%d 至 %d 字符，提供方 %s）",
            len(cleaned_text),
            len(refined_text),
            refine_provider,
        )

        # 步骤四：解析结构化条目
        entries = await run_llm(
            DocumentService.parse_document_to_entries,
            refined_text,
            refine_provider,
            timeout=120,
        )
        if not entries:
            # 解析失败时以全文兜底
            entries = [{"title": title, "content": refined_text}]
        logger.info("步骤四解析 %d 条目", len(entries))

        # 步骤五：写完数据后无事务嵌入
        targets: list[tuple[int, str, str]] = []
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()

            for i, ed in enumerate(entries):
                if i == 0 and placeholder is not None:
                    # 第一条复用占位条目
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

            # 嵌入前释放写锁
            await bg_session.commit()

        # 事务外逐条嵌入并短暂回写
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
                    # 嵌入失败条目不标记已向量化
                    row.is_vectorized = written > 0
                    await bg_session.commit()

        logger.info(
            "PDF %s 处理完成，新建 %d 条目，索引 %d 条",
            entry_id,
            len(entries),
            embedded,
        )

    except asyncio.CancelledError:
        logger.warning("条目 %s 的 PDF 处理已取消", entry_id)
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
    """从公众号链接或正文导入知识条目

    Args:
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    # 正文抓取按上传同口径限流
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
            # 重复导入按幂等返回已有条目
            logger.info("公众号导入跳过重复链接 %s", source_url)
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

    # 嵌入成功后再标记条目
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
    """重建单条知识条目的向量

    Args:
        entry_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")
    # 嵌入前结束读事务
    await session.commit()

    try:
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception as e:
        entry.is_vectorized = False
        await session.commit()
        logger.exception("Reindex failed for knowledge entry %s", entry.id)
        # 嵌入后端不可用返回 503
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
    """逐条重建知识向量集合

    Args:
        upgrade: 布尔结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
        # 读事务不跨逐条嵌入
        await session.commit()

        for entry in batch_entries:
            if session.in_transaction():
                await session.commit()
            try:
                written, version = await asyncio.to_thread(_vectorize_entry, entry, upgrade=upgrade)
            except Exception as e:
                # 原始异常只写入日志
                logger.warning("条目 %s 的批量重建索引失败", entry.id, exc_info=True)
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

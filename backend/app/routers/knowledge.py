"""知识库端点：条目的增删改查、PDF 上传处理流水线与向量重建。"""

import asyncio
import contextlib
import logging
import os
import re
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from ollama import ResponseError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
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
from app.services.document_service import DocumentService
from app.services.knowledge_vector_service import vectorize_entry as _vectorize_entry
from app.services.rag_service import RAGService
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import require_admin
from app.utils.executors import run_llm
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])

_STALE_PDF_MESSAGE = "处理失败：服务重启前未能完成，请重新上传。"
# 内容已入库但语义索引未建立时的统一提示：出现在条目响应的 index_warning 字段。
# 文案固定、不带异常细节 —— 异常文本可能携带类型、URL 或内部路径，见 _index_error_category。
_INDEX_WARNING = "语义索引暂未建立：内容已保存，请稍后在管理页重建索引。"
# “重建全部”按批取整行的大小。特藏重建同款分批（special_collection_service.reindex_items）。
_REINDEX_BATCH_SIZE = 50


def _index_error_category(exc: BaseException) -> str:
    """把向量化异常折算成响应体里的短类别文案。

    原始异常只进日志（exc_info=True）；按异常类型分类，不按异常消息文本匹配。
    """
    if isinstance(exc, (httpx.HTTPError, TimeoutError, ConnectionError, ResponseError)):
        # Ollama 连不上、超时或返回错误响应，最终都落到这几类。
        return "嵌入服务不可用"
    return "向量库写入失败"


def _entry_response(entry: KnowledgeEntry, *, index_warning: str | None = None) -> KnowledgeEntryResponse:
    payload = KnowledgeEntryResponse.model_validate(entry)
    payload.index_warning = index_warning
    return payload


async def recover_stale_pdf_entries() -> int:
    """把上次进程遗留的 `processing` 条目标为 `failed`。

    只在启动时调用：后台任务活在当前进程里，重启后这些行永远不会再被推进。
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
    # 必须有上界：否则 `size=-1` 会以 `LIMIT -1` 传到 SQLAlchemy，而 SQLite 把
    # 它当成「不限量」，整张表连同每行的 PDF/公众号全文 `content` 一起返回。
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    q: str = "",
    category: str = "",
    source: str = "",
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    # 可见性口径（用户裁定，2026-11 终版）：知识库正文与板块**仅管理员可直接
    # 查看**；所有用户（含游客）只能通过智能助手检索获取内容（工具层直查
    # ChromaDB，不经本端点，见 app/tools/knowledge_search.py）。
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
    """读取单条知识库条目；**仅管理员**。

    可见性口径（用户裁定，2026-11 终版）：知识库正文与板块仅管理员可直接查看，
    游客与普通用户只能通过智能助手检索获取内容。因此这里用 `require_admin`
    而非 `get_current_user`——普通登录用户会得到 403 而不是 401，前端拦截器
    只对 401 触发全局登出，403 留在原页面展示权限提示，不会把人踢下线。
    匿名请求仍为 401（`require_admin` 内部先过登录），前端据此提示"该功能
    需要登录"。对话侧检索见 `app/tools/knowledge_search.py`（对所有人开放）。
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

    # 嵌入是最长 120s 的网络调用；先收口 refresh 留下的读事务，不让 WAL 快照
    # 被钉住（对齐 reindex_entry 的做法）。
    await session.commit()

    try:
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception:
        # 条目建好了，索引没建成。内容本身已入库，按 201 返回并在 index_warning
        # 说明；如实报告，不能在没有向量的情况下报 is_vectorized=True。
        logger.warning("Vectorization failed for entry %s", entry.id, exc_info=True)
        entry.is_vectorized = False
        await session.commit()
        # `updated_at` 由库里的 `onupdate` 维护，提交后 SQLAlchemy 无法
        # 预知该值，属性因此过期；序列化前重新加载，否则 pydantic 会在 async
        # greenlet 之外触发懒加载并抛 MissingGreenlet。
        await session.refresh(entry)
        return _entry_response(entry, index_warning=_INDEX_WARNING)

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)
    return KnowledgeEntryResponse.model_validate(entry)


@router.put("/{entry_id}", response_model=KnowledgeEntryResponse)
async def update_entry(
    entry_id: int,
    body: KnowledgeEntryUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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

    # 嵌入是最长 120s 的网络调用；先收口 refresh 留下的读事务，不让 WAL 快照
    # 被钉住（对齐 reindex_entry 的做法）。
    await session.commit()

    try:
        # replace_entry_vectors 先算嵌入再删旧向量，所以这里失败时原有向量分毫未动，
        # 不会出现「条目从检索中消失，而 API 返回 200」。
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception:
        # 内容保存不因索引失败而撤回：与其他成功路径同一契约，返回 200 +
        # is_vectorized=False + index_warning，由管理员稍后显式重建。
        logger.warning("Re-vectorization failed for entry %s", entry.id, exc_info=True)
        entry.is_vectorized = False
        await session.commit()
        await session.refresh(entry)
        return _entry_response(entry, index_warning=_INDEX_WARNING)

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)
    return KnowledgeEntryResponse.model_validate(entry)


@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(status_code=404, detail="条目不存在")

    # 顺序很重要：先把「已索引」标记降下来并提交，再删向量。
    # 反过来（先删向量）如果随后 commit 失败，库里会留下「行还在、标记仍是
    # is_vectorized=True、向量已经没了」的静默丢失 —— 检索永远查不到它，而
    # 所有地方都显示它已索引。降标记后失败，最坏只是孤儿向量，且已被标记出来。
    entry.is_vectorized = False
    await session.commit()

    try:
        deleted_vectors = await asyncio.to_thread(RAGService.delete_entry_vectors, entry_id)
    except Exception as e:
        logger.exception("Failed to delete vectors for knowledge entry %s", entry_id)
        raise HTTPException(status_code=500, detail="删除语义索引失败，请稍后重试。") from e

    # 提交后上面的 `entry` 已过期（expire_on_commit）；再取一次拿到可直接删除的
    # 实例，避免在 async 会话里对过期属性触发隐式加载（MissingGreenlet）。
    entry = await session.get(KnowledgeEntry, entry_id)
    if entry is not None:
        await session.delete(entry)
    await session.commit()
    audit("knowledge_delete", actor_id=_admin.id, target=entry_id, request=request)
    return {"deleted": True, "deleted_vectors": deleted_vectors}


# PDF 上传与统一流水线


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

    `refine_provider` 默认取服务端的 `REFINE_PROVIDER`；DeepSeek API key 只从
    环境变量读，绝不从请求里取。
    """
    # 上传解析是纯 CPU 活（分块读取 + pypdf 读页数 + 抽取），即使调用方是管理员
    # 也要有独立配额：一个合法身份连续上传就能把工作线程池打满。
    # 与 AI 整理的费用配额分开计，否则「整理几次」会把上传额度一起吃掉。
    rate_limit.check(request, _admin, limit=rate_limit.READ_LIMIT, scope="upload")
    if refine:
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

    # 清洗客户端传来的文件名：它既写进 `title`，也用于磁盘上的文件名。
    # os.path.basename 已经能挡住目录穿越，这里再剥掉控制字符并限制长度。
    raw_name = os.path.basename(file.filename or "upload.pdf")
    raw_name = re.sub(r"[\x00-\x1f\x7f]", "", raw_name)[:120]
    safe_filename = f"{uuid.uuid4().hex}_{raw_name}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    # 写盘放到线程：这是全项目唯一的异步文件写入点，为它保留 aiofiles 依赖
    # 不值得，一次 to_thread 的粒度已经足够。
    await asyncio.to_thread(Path(file_path).write_bytes, content)

    # 页数在启动后台流水线前检查：200 页的解析是分钟级 CPU 占用，等任务开始
    # 才失败会让客户端先拿到 202、再在状态轮询里看到一个迟到的 failed。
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

    # 从这里开始，任何失败都要同时清理保存的文件与占位行：漏掉任一项，要么是已
    # 上传的文件留在磁盘上，要么是留下一条永远 `status='processing'` 的行 —— 客户
    # 端拿不到 entry_id，也就永远查不到它。
    from app.main import track_background_task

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
        # PDF 上传建出的条目同样算一次 create 审计；放在任务登记之后，
        # 回滚路径（任务登记失败）不会留下一条没落库的审计。
        audit("knowledge_create", actor_id=_admin.id, target=entry_id, request=request)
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
        raise HTTPException(status_code=500, detail="上传处理失败，请稍后重试。") from e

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
    """统一的 PDF 流水线：提取 → 清洗 → 整理 → 解析 → 嵌入。

    不分块，每条知识条目对应一个向量。失败或被取消时把占位条目标为
    `status="failed"`，绝不留在 `processing`。
    """
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session as bg_session_factory

    refine_provider = refine_provider or REFINE_PROVIDER

    async def _mark_failed() -> None:
        async with bg_session_factory() as bg_session:
            result = await bg_session.execute(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            placeholder = result.scalar_one_or_none()
            if placeholder:
                placeholder.status = "failed"
                placeholder.content = "处理失败：请重新上传或联系管理员检查日志。"
                await bg_session.commit()

    try:
        # 步骤 1：从 PDF 提取文本（防御性传上页数上限，任务入口已拒绝超限文件）
        raw_text = await asyncio.to_thread(DocumentService.extract_text_from_pdf, file_path, MAX_PDF_PAGES)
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
        #
        # 回归绊线：写事务里不得夹着嵌入调用。SQLite 写锁一旦被跨在每一次 Ollama
        # 往返上，一个产出 N 条目的 PDF 就会把锁按住 N 次网络调用，任何并发写入
        # （例如另一个用户发一条对话消息）都会报 database is locked。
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
        # 关闭进程会取消后台任务，而 CancelledError 不是 Exception：不单独接住的话
        # 占位条目永远停在 processing，管理页面上留下一条转不完的僵尸行。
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

    # 嵌入是最长 120s 的网络调用；先收口 refresh 留下的读事务，不让 WAL 快照
    # 被钉住（对齐 reindex_entry 的做法）。
    await session.commit()

    try:
        # 先嵌入再报成功：嵌入失败时条目仍会留在知识库列表里，必须同时把它标成
        # 未向量化，否则用户看到的是一条永远检索不到却没有异常说明的记录。
        written, _ = await asyncio.to_thread(_vectorize_entry, entry)
    except Exception:
        # 内容本身已入库，按 200 返回并在 index_warning 说明，与 create/update
        # 同一契约；异常细节只进日志，不进响应体。
        logger.warning("WeChat import embedding failed for entry %s", entry.id, exc_info=True)
        entry.is_vectorized = False
        await session.commit()
        await session.refresh(entry)
        return _entry_response(entry, index_warning=_INDEX_WARNING)

    entry.is_vectorized = written > 0
    await session.commit()
    await session.refresh(entry)

    return KnowledgeEntryResponse.model_validate(entry)


# 重建索引端点


@router.post("/{entry_id}/reindex")
async def reindex_entry(
    entry_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
    """重建整个知识 collection。

    每条都走 `replace_entry_vectors`，它先算嵌入再删该条目的旧向量。集合不在开头
    被清空，所以嵌入后端故障时既不会毁掉整个索引，也不可能照样返回 200。

    一条都索引不了时返回非 2xx；部分成功返回 200，但带上明确的 `failed` 计数与逐条
    错误，调用方不会把它误当成一次干净的重建。
    """
    # 只先取 id，再按批取整行：一次 select 全表会把全部条目正文（含 PDF/公众号
    # 全文）一次性读进内存；分批后峰值只与批大小有关（对齐特藏 reindex_items）。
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
            # 版本号在事件循环线程上回写：`_vectorize_entry` 在工作线程里跑，
            # 而 `entry` 是绑在这个会话上的 ORM 对象。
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


# 向量化单条条目的实现在 `app/services/knowledge_vector_service.py`：
# 管理端单条/批量重建与索引管理任务共用同一份版本判断。

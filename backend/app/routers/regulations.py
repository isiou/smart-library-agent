"""规章制度端点：检索、增删改与向量重建。"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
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
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import get_optional_user, require_admin
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/regulations", tags=["regulations"])

# 内容已入库但语义索引未建立时的统一提示，与知识库路由同一口径。
_INDEX_WARNING = "语义索引暂未建立：内容已保存，请稍后在管理页重建索引。"


def _regulation_response(regulation: Regulation, *, index_warning: str | None = None) -> RegulationResponse:
    """构造规章响应并附加索引提示。"""
    payload = RegulationResponse.model_validate(regulation)
    payload.index_warning = index_warning
    return payload


async def _search_regulations_response(
    *,
    request: Request,
    q: str,
    category: str,
    page: int,
    size: int,
    session: AsyncSession,
    current_user,
) -> RegulationSearchResult:
    """规章检索的共用实现。"""
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="regulations_read")
    offset, limit = page_window(page, size)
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

    query = query.order_by(Regulation.title).offset(offset).limit(limit)
    result = await session.execute(query)
    regulations = result.scalars().all()

    return RegulationSearchResult(
        items=[RegulationResponse.model_validate(r) for r in regulations],
        total=total,
        page=page,
        size=size,
    )


@router.get("", response_model=RegulationSearchResult)
async def browse_regulations(
    request: Request,
    q: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """规章集合查询（REST 风格）；`/search` 是历史兼容别名。

    Args:
        q: 检索词
        category: 分类名
        page: 页码，从 1 开始
        size: 每页条数
    """
    return await _search_regulations_response(
        request=request,
        q=q,
        category=category,
        page=page,
        size=size,
        session=session,
        current_user=current_user,
    )


@router.get("/search", response_model=RegulationSearchResult)
async def search_regulations(
    request: Request,
    q: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """规章检索的兼容别名；新调用方请使用 `GET /api/v1/regulations`。

    Args:
        q: 检索词
        category: 分类名
        page: 页码，从 1 开始
        size: 每页条数
    """
    return await _search_regulations_response(
        request=request,
        q=q,
        category=category,
        page=page,
        size=size,
        session=session,
        current_user=current_user,
    )


@router.get("/{regulation_id}", response_model=RegulationResponse)
async def get_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """获取规章详情。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="规章不存在")
    return RegulationResponse.model_validate(regulation)


@router.post("", response_model=RegulationResponse, status_code=201)
async def create_regulation(
    body: RegulationCreate,
    request: Request,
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
    audit("regulation_create", actor_id=_admin.id, target=regulation.id, request=request)

    # 嵌入是最长 120s 的网络调用；先收口 refresh 留下的读事务，不让 WAL 快照被钉住。
    await session.commit()

    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=regulation.id,
            content=body.content,
            title=body.title,
            category=body.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=False,
        )
    except Exception:
        logger.warning("Failed to vectorize regulation %s", regulation.id, exc_info=True)
        regulation.is_vectorized = False
        await session.commit()
        await session.refresh(regulation)
        return _regulation_response(regulation, index_warning=_INDEX_WARNING)

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)

    return RegulationResponse.model_validate(regulation)


@router.put("/{regulation_id}", response_model=RegulationResponse)
async def update_regulation(
    regulation_id: int,
    body: RegulationUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新规章制度（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="规章不存在")

    if body.title is not None:
        regulation.title = body.title
    if body.content is not None:
        regulation.content = body.content
    if body.category is not None:
        regulation.category = body.category
    if "effective_date" in body.model_fields_set:
        regulation.effective_date = body.effective_date

    await session.commit()
    await session.refresh(regulation)
    audit("regulation_update", actor_id=_admin.id, target=regulation.id, request=request)

    if not (body.model_fields_set & {"title", "content", "category"}):
        return RegulationResponse.model_validate(regulation)

    # 嵌入是最长 120s 的网络调用；先收口 refresh 留下的读事务，不让 WAL 快照被钉住。
    await session.commit()

    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=regulation.id,
            content=regulation.content,
            title=regulation.title,
            category=regulation.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=False,
        )
    except Exception:
        logger.warning("Failed to re-vectorize regulation %s", regulation.id, exc_info=True)
        regulation.is_vectorized = False
        await session.commit()
        await session.refresh(regulation)
        return _regulation_response(regulation, index_warning=_INDEX_WARNING)

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)
    return RegulationResponse.model_validate(regulation)


@router.delete("/{regulation_id}")
async def delete_regulation(
    regulation_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除规章制度（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="规章不存在")

    regulation.is_vectorized = False
    await session.commit()

    try:
        deleted_vectors = await asyncio.to_thread(
            RAGService.delete_entry_vectors, regulation_id, "regulations"
        )
    except Exception as e:
        # 向量没删掉、行保留且已标 False：不谎称已索引，管理员重试删除即可收敛。
        logger.exception("Failed to delete regulation %s vectors from ChromaDB", regulation_id)
        raise HTTPException(status_code=500, detail="删除语义索引失败，请稍后重试。") from e

    await session.delete(regulation)
    await session.commit()
    audit("regulation_delete", actor_id=_admin.id, target=regulation_id, request=request)

    return {"deleted": True, "deleted_vectors": deleted_vectors}


@router.post("/{regulation_id}/reindex")
async def reindex_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建单条规章的向量索引（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    reg = result.scalar_one_or_none()
    if not reg:
        raise HTTPException(status_code=404, detail="规章不存在")
    if not reg.content.strip():
        raise HTTPException(status_code=400, detail="规章内容不能为空")
    # 嵌入是网络调用；先结束读事务，失败回写时再开短事务。
    await session.commit()

    try:
        written = await asyncio.to_thread(
            RAGService.replace_entry_vectors,
            entry_id=reg.id,
            content=reg.content,
            title=reg.title,
            category=reg.category or "general",
            source="manual",
            collection_name="regulations",
            chunked=False,
        )
    except Exception as e:
        reg.is_vectorized = False
        await session.commit()
        logger.warning("Failed to reindex regulation %s", reg.id, exc_info=True)
        # 嵌入后端不可用属于「依赖不可用」，503 而不是 500；文案固定，不透传异常细节。
        raise HTTPException(
            status_code=503,
            detail="重建索引失败，请稍后重试。原有索引未被破坏。",
        ) from e

    reg.is_vectorized = written > 0
    await session.commit()
    return {"status": "indexed", "regulation_id": regulation_id, "vectors": written}


@router.post("/reindex-all")
async def reindex_regulations(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建所有规章制度的向量索引（仅管理员）。"""
    result = await session.execute(select(Regulation))
    regulations = result.scalars().all()
    # 先结束读事务；否则整个循环的嵌入都跨在同一个 WAL 快照上。
    await session.commit()

    indexed = 0
    errors = 0
    for reg in regulations:
        if session.in_transaction():
            await session.commit()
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
                chunked=False,
            )
            reg.is_vectorized = written > 0
            if written:
                indexed += 1
        except Exception:
            reg.is_vectorized = False
            logger.warning("Failed to reindex regulation %s", reg.id, exc_info=True)
            errors += 1

    await session.commit()
    return {
        "total": len(regulations),
        "indexed": indexed,
        "errors": errors,
        # 不返回 `cleared` 字段：重建前不清空 collection，也就没有东西可报告。
        "failed": errors,
    }

"""规章制度检索、增删改与向量重建端点"""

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

# 与知识库路由一致的索引缺失统一提示
_INDEX_WARNING = "语义索引暂未建立：内容已保存，请稍后在管理页重建索引。"


def _regulation_response(regulation: Regulation, *, index_warning: str | None = None) -> RegulationResponse:
    """构造规章响应并附加索引提示"""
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
    """执行规章检索的共用实现"""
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
    """分页查询规章，/search 为兼容别名

    Args:
        q: 检索词
        category: 分类名
        page: 页码，从 1 开始
        size: 每页条数
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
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
    """规章检索兼容别名，新调用方应使用 `GET /api/v1/regulations`

    Args:
        q: 检索词
        category: 分类名
        page: 页码，从 1 开始
        size: 每页条数
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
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
    """获取规章详情

    Args:
        regulation_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
    """创建新规章制度

    Args:
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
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

    # 嵌入为网络调用，先结束读事务避免钉住 WAL 快照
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
        logger.warning("规章 %s 向量化失败", regulation.id, exc_info=True)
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
    """更新规章制度

    Args:
        regulation_id: 整数结果
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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

    # 嵌入为网络调用，先结束读事务避免钉住 WAL 快照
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
        logger.warning("规章 %s 重新向量化失败", regulation.id, exc_info=True)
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
    """删除规章制度

    Args:
        regulation_id: 整数结果
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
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
        # 向量删除失败时保留行并标记未索引以便重试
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
    """重建单条规章的向量索引

    Args:
        regulation_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    reg = result.scalar_one_or_none()
    if not reg:
        raise HTTPException(status_code=404, detail="规章不存在")
    if not reg.content.strip():
        raise HTTPException(status_code=400, detail="规章内容不能为空")
    # 先结束读事务，失败回写时再开短事务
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
        logger.warning("规章 %s 重建索引失败", reg.id, exc_info=True)
        # 嵌入后端不可用按依赖不可用返回 503，不透传异常细节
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
    """重建所有规章制度的向量索引

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    result = await session.execute(select(Regulation))
    regulations = result.scalars().all()
    # 先结束读事务避免整个循环共用同一 WAL 快照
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
            logger.warning("规章 %s 重建索引失败", reg.id, exc_info=True)
            errors += 1

    await session.commit()
    return {
        "total": len(regulations),
        "indexed": indexed,
        "errors": errors,
        # 重建前不清空 collection，因此不返回 cleared 字段
        "failed": errors,
    }

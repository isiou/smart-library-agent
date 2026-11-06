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
from app.utils.auth import get_optional_user, require_admin
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/regulations", tags=["regulations"])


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
    """规章集合查询（REST 风格）；`/search` 是历史兼容别名。"""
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
    """规章检索的兼容别名；新调用方请使用 `GET /api/v1/regulations`。"""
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
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="规章不存在")
    return RegulationResponse.model_validate(regulation)


@router.post("", response_model=RegulationResponse, status_code=201)
async def create_regulation(
    body: RegulationCreate,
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

    # 向量化到 ChromaDB 的 regulations collection。失败就保持 is_vectorized=False，
    # 不谎报成功。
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
    except Exception as e:
        logger.warning("Failed to vectorize regulation %s: %s", regulation.id, e)
        written = 0

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)

    return RegulationResponse.model_validate(regulation)


@router.put("/{regulation_id}", response_model=RegulationResponse)
async def update_regulation(
    regulation_id: int,
    body: RegulationUpdate,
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

    # 只改生效日期等元数据时不要重建向量：嵌入是外部调用，失败会把一次纯元数据
    # 更新变成 500，也会让离线环境无法编辑日期。正文、题名与分类才影响检索文本。
    if not (body.model_fields_set & {"title", "content", "category"}):
        return RegulationResponse.model_validate(regulation)

    # 重建向量。先嵌入再删除是关键：回归绊线 —— 先删旧向量再嵌入并吞掉嵌入失败时，
    # 更新失败仍返回 200 且 is_vectorized=true，而该规章一个向量都没有，
    # 已从检索中静默消失。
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
    except Exception as e:
        regulation.is_vectorized = False
        await session.commit()
        logger.warning("Failed to re-vectorize regulation %s: %s", regulation.id, e)
        raise HTTPException(
            status_code=500,
            detail=(f"内容已保存，但重建向量索引失败：{e}。原有索引未被破坏，请稍后重试。"),
        ) from e

    regulation.is_vectorized = written > 0
    await session.commit()
    await session.refresh(regulation)
    return RegulationResponse.model_validate(regulation)


@router.delete("/{regulation_id}")
async def delete_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除规章制度（仅管理员）。"""
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="规章不存在")

    # 先删 ChromaDB 里的向量再删 SQL 行，否则失败会留下再也无法从数据库定位的
    # 孤儿向量。
    try:
        import asyncio

        deleted_vectors = await asyncio.to_thread(
            RAGService.delete_entry_vectors, regulation_id, "regulations"
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).exception(
            "Failed to delete regulation %s vectors from ChromaDB", regulation_id
        )
        raise HTTPException(status_code=500, detail="删除语义索引失败，请稍后重试。") from e

    await session.delete(regulation)
    await session.commit()

    return {"deleted": True, "deleted_vectors": deleted_vectors}


@router.post("/{regulation_id}/reindex")
async def reindex_regulation(
    regulation_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建单条规章的向量索引（仅管理员）。"""
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    reg = result.scalar_one_or_none()
    if not reg:
        raise HTTPException(status_code=404, detail="规章不存在")
    if not reg.content.strip():
        raise HTTPException(status_code=400, detail="规章内容不能为空")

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
        logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
        raise HTTPException(
            status_code=500,
            detail="重建索引失败，请稍后重试。原有索引未被破坏。",
        ) from e

    reg.is_vectorized = written > 0
    await session.commit()
    if written == 0:
        raise HTTPException(status_code=422, detail="该规章内容为空，没有可索引的内容")
    return {"status": "indexed", "regulation_id": regulation_id, "vectors": written}


@router.post("/reindex-all")
async def reindex_regulations(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重建所有规章制度的向量索引（仅管理员）。"""
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    result = await session.execute(select(Regulation))
    regulations = result.scalars().all()
    # 先结束读事务；否则整个循环的嵌入都跨在同一个 WAL 快照上。
    await session.commit()

    # 刻意不在开头清空 collection：那样做会在嵌入后端故障时毁掉整个索引，
    # 却照样返回 200。replace_entry_vectors 是逐条先嵌入再替换该条目的向量。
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
        except Exception as e:
            reg.is_vectorized = False
            logger.warning("Failed to reindex regulation %s: %s", reg.id, e)
            errors += 1

    await session.commit()
    return {
        "total": len(regulations),
        "indexed": indexed,
        "errors": errors,
        # 不返回 `cleared` 字段：重建前不清空 collection，也就没有东西可报告。
        "failed": errors,
    }

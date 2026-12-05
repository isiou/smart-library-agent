"""特藏数字人文端点"""

import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Exhibition,
    ExhibitionStop,
    KnowledgeEntityAlias,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.database.session import async_session, get_session
from app.schemas.special_collection import (
    CurationRequest,
    EntityAliasCreate,
    EntityAliasOut,
    EntitySuggestionOut,
    ExhibitionOut,
    ExhibitionStatusUpdate,
    ExhibitionUpdate,
    GraphOut,
    GraphStatsOut,
    ScholarProfileOut,
    SpecialCollectionCreate,
    SpecialCollectionImportRequest,
    SpecialCollectionOut,
    SpecialCollectionSearchOut,
    SpecialCollectionStatusUpdate,
    SpecialCollectionUpdate,
    TripleOut,
)
from app.schemas.tasks import TaskAcceptedOut, TaskConflictOut
from app.services import special_collection_service as scs
from app.services import task_service
from app.services.document_service import DocumentService
from app.services.graph_alignment import normalize_entity_name
from app.utils import rate_limit
from app.utils.audit import audit
from app.utils.auth import get_optional_user, is_admin, require_admin
from app.utils.datetimes import as_local_iso, now_local_iso, now_local_naive
from app.utils.executors import run_rag
from app.utils.model_errors import is_model_unavailable_error
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/special-collections", tags=["special-collections"])

_GRAPH_STATS_TTL_SECONDS = 30.0
_graph_stats_cache: tuple[float, dict] | None = None
_graph_stats_lock = asyncio.Lock()


def _invalidate_graph_stats() -> None:
    """数据变更后失效统计缓存"""
    global _graph_stats_cache
    _graph_stats_cache = None


def _extract_error_category(exc: BaseException) -> str:
    """将批量重抽异常映射为短类别文案"""
    if is_model_unavailable_error(exc):
        # 模型调用异常归入同一类别
        return "模型服务不可用"
    return "三元组抽取失败"


async def _triple_counts(session: AsyncSession, item_ids: list[int]) -> dict[int, int]:
    """统计各条目的三元组数量"""
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(KnowledgeTriple.item_id, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(item_ids))
            .group_by(KnowledgeTriple.item_id)
        )
    ).all()
    return dict(rows)


def _to_out(
    item: SpecialCollectionItem,
    triple_count: int = 0,
    *,
    include_content: bool = True,
) -> SpecialCollectionOut:
    """构造特藏条目响应"""
    return SpecialCollectionOut(
        id=item.id,
        title=item.title,
        collection_type=item.collection_type,
        collection_type_label=scs.COLLECTION_TYPES.get(item.collection_type, "特藏"),
        creator=item.creator,
        era=item.era,
        language=item.language,
        carrier=item.carrier,
        description=item.description,
        content=item.content if include_content else None,
        source_url=item.source_url,
        keywords=item.keywords,
        is_vectorized=bool(item.is_vectorized),
        is_scholar=scs.is_scholar_source(item.source_url),
        status=item.status or "completed",
        archived_at=item.archived_at,
        archive_reason=item.archive_reason,
        has_content_archive=bool(item.content_archive),
        triple_count=triple_count,
    )


@router.get("/types")
async def list_types():
    """查询特藏类别字典

    Returns:
        处理结果
    """
    return [{"value": k, "label": v} for k, v in scs.COLLECTION_TYPES.items()]


@router.get("/search", response_model=SpecialCollectionSearchOut)
async def search(
    request: Request,
    q: str = Query(default=""),
    collection_type: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    include_archived: bool = Query(default=False, description="仅管理员生效：包含清理后归档的条目"),
    status: str = Query(
        default="",
        description="active / archived / all（仅管理员）；active 表示未归档（含 status 为 completed 或未录入的条目）",
    ),
    include_content: bool = Query(default=False, description="是否在列表里返回完整正文（默认不返回）"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """按元数据检索特藏

    Args:
        q: 检索词
        collection_type: 特藏类型
        page: 页码
        size: 每页条数
        include_archived: 是否含归档条目
        status: 状态值
        include_content: 是否返回正文
        request: 请求参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    offset, limit = page_window(page, size)
    query = select(SpecialCollectionItem)
    # 非管理员强制按活跃状态过滤
    if is_admin(current_user):
        mode = (status or ("all" if include_archived else "active")).lower()
        if mode not in {"active", "archived", "all"}:
            raise HTTPException(status_code=422, detail="status 只能是 active / archived / all")
    else:
        mode = "active"
    if mode == "archived":
        query = query.where(SpecialCollectionItem.status == scs.ARCHIVED_STATUS)
    elif mode == "active":
        query = query.where(
            or_(
                SpecialCollectionItem.status.is_(None),
                SpecialCollectionItem.status != scs.ARCHIVED_STATUS,
            )
        )
    if q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        query = query.where(
            or_(
                SpecialCollectionItem.title.ilike(pattern, escape="\\"),
                SpecialCollectionItem.creator.ilike(pattern, escape="\\"),
                SpecialCollectionItem.description.ilike(pattern, escape="\\"),
                SpecialCollectionItem.era.ilike(pattern, escape="\\"),
            )
        )
    if collection_type:
        query = query.where(SpecialCollectionItem.collection_type == collection_type)

    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    rows = (
        (await session.execute(query.order_by(SpecialCollectionItem.id.desc()).offset(offset).limit(limit)))
        .scalars()
        .all()
    )

    counts = await _triple_counts(session, [r.id for r in rows])
    return SpecialCollectionSearchOut(
        items=[_to_out(r, counts.get(r.id, 0), include_content=include_content) for r in rows],
        total=total,
        page=page,
        size=size,
    )


@router.get("/semantic")
async def semantic_search(
    request: Request,
    q: str = Query(..., min_length=1),
    top_k: int = Query(default=5, ge=1, le=20),
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """特藏语义检索

    Args:
        request: 请求参数
        q: 文本结果
        top_k: 整数结果
        session: 会话参数
        _current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    try:
        hits = await run_rag(scs.retrieve_special, q, top_k=top_k)
    except Exception as exc:
        logger.exception("special collection semantic search failed")
        raise HTTPException(status_code=503, detail="特藏检索服务暂时不可用，请稍后重试。") from exc

    # 过滤归档与内容已变更的命中项
    hits = await scs.filter_active_hits(session, hits)
    return {"query": q, "items": hits}


@router.get("/graph", response_model=GraphOut)
async def graph(
    request: Request,
    collection_type: str | None = None,
    item_id: int | None = None,
    predicate: str | None = Query(
        default=None,
        description="只看某一类关系（发表 / 刊载于 / 任职于 / 发表日期 …）",
    ),
    subject: str | None = Query(default=None, description="以某个实体为中心的自我网络（匹配起点或终点）"),
    keyword: str | None = Query(
        default=None,
        description="以某个关键词为中心，返回命中资料及其主体实体；关键词同时是实体时改按实体自我网络返回",
    ),
    limit: int = Query(default=300, ge=1, le=1000),
    fuse: bool = Query(default=True, description="合并同一 (源, 谓词, 目标) 的重复关系"),
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """查询知识图谱邻接数据

    Args:
        collection_type: 特藏类型
        item_id: 条目标识
        predicate: 关系谓词
        subject: 主语
        keyword: 关键词
        limit: 返回条数上限
        fuse: 是否融合多路结果
        request: 请求参数
        session: 会话参数
        _current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    if subject and keyword:
        raise HTTPException(status_code=422, detail="subject 与 keyword 不能同时使用")
    return GraphOut(
        **await scs.load_graph(
            session,
            collection_type=collection_type,
            item_id=item_id,
            predicate=predicate,
            subject=subject,
            keyword=keyword,
            limit=limit,
            fuse=fuse,
        )
    )


@router.get("/graph/entities", response_model=list[EntitySuggestionOut])
async def graph_entities(
    request: Request,
    q: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(default=10, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """查询实体候选项

    Args:
        request: 请求参数
        q: 文本结果
        limit: 整数结果
        session: 会话参数
        _current_user: 参数值

    Returns:
        处理结果
    """
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    return [EntitySuggestionOut(**row) for row in await scs.entity_suggestions(session, q, limit=limit)]


@router.get("/graph/aliases", response_model=list[EntityAliasOut])
async def list_entity_aliases(
    q: str = Query(default="", max_length=100),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询实体别名列表

    Args:
        q: 文本结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    query = select(KnowledgeEntityAlias).order_by(KnowledgeEntityAlias.canonical, KnowledgeEntityAlias.alias)
    if q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        query = query.where(
            or_(
                KnowledgeEntityAlias.alias.ilike(pattern, escape="\\"),
                KnowledgeEntityAlias.canonical.ilike(pattern, escape="\\"),
            )
        )
    rows = (await session.execute(query.limit(200))).scalars().all()
    return [
        EntityAliasOut(
            id=row.id,
            alias=row.alias,
            canonical=row.canonical,
            kind=row.kind,
            note=row.note,
        )
        for row in rows
    ]


@router.post("/graph/aliases", response_model=EntityAliasOut, status_code=201)
async def create_entity_alias(
    body: EntityAliasCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """登记人工实体别名

    Args:
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    alias = body.alias.strip()
    canonical = body.canonical.strip()
    if not alias or not canonical:
        raise HTTPException(status_code=422, detail="别名与规范名不能为空")
    if normalize_entity_name(alias) == normalize_entity_name(canonical):
        raise HTTPException(status_code=422, detail="别名与规范名归一化后相同，无需登记")

    rows = (await session.execute(select(KnowledgeEntityAlias.alias, KnowledgeEntityAlias.canonical))).all()
    normalized = {normalize_entity_name(a): normalize_entity_name(c) for a, c in rows}
    if normalize_entity_name(alias) in normalized:
        raise HTTPException(status_code=409, detail="该别名已登记")

    def resolves(value: str) -> str:
        """resolves信息

        Args:
            value: 文本结果

        Returns:
            文本结果
        """
        seen: set[str] = set()
        while value in normalized and value not in seen:
            seen.add(value)
            value = normalized[value]
        return value

    # 检测新别名是否形成环
    if resolves(normalize_entity_name(canonical)) == normalize_entity_name(alias):
        raise HTTPException(status_code=422, detail="别名关系会形成环")

    row = KnowledgeEntityAlias(
        alias=alias,
        canonical=canonical,
        kind=body.kind,
        note=body.note,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="该别名已登记") from exc
    await session.refresh(row)
    return EntityAliasOut(
        id=row.id,
        alias=row.alias,
        canonical=row.canonical,
        kind=row.kind,
        note=row.note,
    )


@router.delete("/graph/aliases/{alias_id}")
async def delete_entity_alias(
    alias_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除实体别名

    Args:
        alias_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    row = await session.get(KnowledgeEntityAlias, alias_id)
    if row is None:
        raise HTTPException(status_code=404, detail="别名不存在")
    await session.delete(row)
    await session.commit()
    return {"deleted": True}


@router.get("/graph/stats", response_model=GraphStatsOut)
async def graph_stats(
    request: Request,
    session: AsyncSession = Depends(get_session),
    _current_user=Depends(get_optional_user),
):
    """查询图谱聚合统计

    Args:
        request: 请求参数
        session: 会话参数
        _current_user: 参数值

    Returns:
        处理结果
    """
    # 聚合端点需限流以防反复触发
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    global _graph_stats_cache

    def _cached() -> dict | None:
        """cached信息"""
        if _graph_stats_cache is None:
            return None
        if time.monotonic() - _graph_stats_cache[0] >= _GRAPH_STATS_TTL_SECONDS:
            return None
        return _graph_stats_cache[1]

    if (cached := _cached()) is not None:
        return GraphStatsOut(**cached)
    # 冷缓存并发时只放行一个聚合请求
    async with _graph_stats_lock:
        if (cached := _cached()) is not None:
            return GraphStatsOut(**cached)
        stats = await scs.graph_stats(session)
        _graph_stats_cache = (time.monotonic(), stats)
    return GraphStatsOut(**stats)


def _public_source_url(value) -> str | None:
    """将演示数据标记还原为网络来源"""
    return scs.public_source_url(value)


async def _exhibition_detail(session: AsyncSession, row: Exhibition) -> ExhibitionOut:
    """构造展线详情"""
    rows = (
        await session.execute(
            select(ExhibitionStop, SpecialCollectionItem)
            .outerjoin(
                SpecialCollectionItem,
                SpecialCollectionItem.id == ExhibitionStop.item_id,
            )
            .where(ExhibitionStop.exhibition_id == row.id)
            .order_by(ExhibitionStop.order_index)
        )
    ).all()
    stops = []
    for stop, item in rows:
        visible = item if item is not None and item.status != scs.ARCHIVED_STATUS else None
        stops.append(
            {
                "order": stop.order_index,
                "section_index": stop.section_index or 0,
                "item_id": stop.item_id,
                "title": stop.title,
                "caption": stop.caption,
                "item_title": visible.title if visible else None,
                "collection_type": visible.collection_type if visible else None,
                "collection_type_label": scs.COLLECTION_TYPES.get(
                    visible.collection_type if visible else "", ""
                ),
                "is_scholar": (scs.is_scholar_source(visible.source_url) if visible else False),
                "creator": visible.creator if visible else None,
                "era": visible.era if visible else None,
                "description": visible.description if visible else None,
                "source_url": (_public_source_url(visible.source_url) if visible else None),
            }
        )
    return ExhibitionOut(
        id=row.id,
        title=row.title,
        subtitle=row.subtitle,
        period=row.period,
        curator=row.curator,
        theme=row.theme,
        description=row.description,
        narrative=row.narrative,
        tags=row.tags or [],
        sections=row.sections or [],
        graph_nodes=row.graph_nodes or [],
        layout=row.layout or {},
        sources=row.sources or [],
        status=row.status or "published",
        provider=row.provider,
        stops=stops,
        created_at=as_local_iso(row.created_at),
        updated_at=as_local_iso(row.updated_at),
    )


@router.get("/exhibitions", response_model=list[ExhibitionOut])
async def list_exhibitions(
    include_unpublished: bool = Query(default=False, description="仅管理员生效：包含草稿与归档展线"),
    status: str | None = Query(default=None, description="published / draft / archived（仅管理员）"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """查询已发布的展线列表

    Args:
        include_unpublished: 布尔结果
        status: 状态参数
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
    query = select(Exhibition)
    if is_admin(current_user) and include_unpublished:
        if status:
            query = query.where(Exhibition.status == status)
    else:
        query = query.where(Exhibition.status == "published")
    rows = (
        (await session.execute(query.order_by(Exhibition.updated_at.desc(), Exhibition.id.desc()).limit(100)))
        .scalars()
        .all()
    )
    return [
        ExhibitionOut(
            id=row.id,
            title=row.title,
            subtitle=row.subtitle,
            period=row.period,
            curator=row.curator,
            theme=row.theme,
            description=row.description,
            narrative=row.narrative,
            tags=row.tags or [],
            sections=row.sections or [],
            graph_nodes=row.graph_nodes or [],
            layout=row.layout or {},
            sources=row.sources or [],
            status=row.status or "published",
            provider=row.provider,
            stops=row.stops or [],
            created_at=as_local_iso(row.created_at),
            updated_at=as_local_iso(row.updated_at),
        )
        for row in rows
    ]


@router.get("/exhibitions/{exhibition_id}", response_model=ExhibitionOut)
async def get_exhibition(
    exhibition_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """查询单条展线详情

    Args:
        exhibition_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    row = await session.get(Exhibition, exhibition_id)
    if row is None or (not is_admin(current_user) and (row.status or "published") != "published"):
        raise HTTPException(status_code=404, detail="展览不存在")
    return await _exhibition_detail(session, row)


async def _run_curation_task(task_id: str, body: CurationRequest, user_id: int | None) -> dict:
    """后台保存策展结果"""
    async with async_session() as session:
        try:
            exhibition = await scs.generate_exhibition(
                session,
                theme=body.theme,
                description=body.description,
                collection_type=body.collection_type,
                item_ids=body.item_ids,
                stop_count=body.stop_count,
                user_id=user_id,
            )
        except Exception as exc:
            raise RuntimeError("策展生成失败，请稍后重试。") from exc

        if exhibition is None:
            raise ValueError("没有可用于策展的特藏资料，或模型输出无法解析。请先录入特藏资料后重试。")
        task_service.update_progress(task_id, 90)
        audit("exhibition_create", actor_id=user_id, target=exhibition.id)
        detail = await _exhibition_detail(session, exhibition)
        return detail.model_dump(mode="json")


@router.post(
    "/exhibitions",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def create_exhibition(
    request: Request,
    body: CurationRequest,
    _admin=Depends(require_admin),
):
    """后台执行虚拟策展

    Args:
        request: 请求参数
        body: 参数值
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    if body.collection_type and body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="未知的特藏类别")
    # 后台任务前取出主键以脱离请求会话
    user_id = _admin.id
    try:
        record = task_service.start_task(
            "AI 策展",
            task_service.KEY_CURATION,
            lambda task_id: _run_curation_task(task_id, body, user_id),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


@router.put("/exhibitions/{exhibition_id}", response_model=ExhibitionOut)
async def update_exhibition(
    exhibition_id: int,
    request: Request,
    body: ExhibitionUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新策展元数据与展项

    Args:
        exhibition_id: 整数结果
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    row = await session.get(Exhibition, exhibition_id)
    if row is None:
        raise HTTPException(status_code=404, detail="展览不存在")

    updates = body.model_dump(exclude_unset=True, exclude_none=True)
    stops = updates.pop("stops", None)
    if "sections" in updates and not isinstance(updates["sections"], list):
        raise HTTPException(status_code=422, detail="sections 必须是数组")
    try:
        await scs.update_exhibition(session, row, updates=updates, stops=stops)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # 审计只记动作与主键
    audit("exhibition_update", actor_id=_admin.id, target=exhibition_id, request=request)
    return await _exhibition_detail(session, row)


@router.patch("/exhibitions/{exhibition_id}/status", response_model=ExhibitionOut)
async def update_exhibition_status(
    exhibition_id: int,
    request: Request,
    body: ExhibitionStatusUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """管理展线状态

    Args:
        exhibition_id: 整数结果
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    row = await session.get(Exhibition, exhibition_id)
    if row is None:
        raise HTTPException(status_code=404, detail="展览不存在")
    if body.status == "published":
        stop_rows = (
            (
                await session.execute(
                    select(ExhibitionStop.item_id).where(ExhibitionStop.exhibition_id == exhibition_id)
                )
            )
            .scalars()
            .all()
        )
        if not stop_rows:
            raise HTTPException(status_code=422, detail="空展线不能发布，请先补充展项")
        active_stops = set(
            (
                await session.execute(
                    select(SpecialCollectionItem.id).where(
                        SpecialCollectionItem.id.in_([item_id for item_id in stop_rows if item_id]),
                        or_(
                            SpecialCollectionItem.status.is_(None),
                            SpecialCollectionItem.status != scs.ARCHIVED_STATUS,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not active_stops or any(item_id is None or item_id not in active_stops for item_id in stop_rows):
            raise HTTPException(status_code=422, detail="展线包含已归档或不存在的藏品，不能发布")
    try:
        scs.set_exhibition_status(row, body.status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    await session.refresh(row)
    status_action = {
        "published": "exhibition_publish",
        "archived": "exhibition_archive",
        "draft": "exhibition_unpublish",
    }.get(body.status, "exhibition_status")
    audit(status_action, actor_id=_admin.id, target=exhibition_id, request=request)
    return await _exhibition_detail(session, row)


@router.delete("/exhibitions/{exhibition_id}")
async def delete_exhibition(
    exhibition_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除展线及其展项

    Args:
        exhibition_id: 整数结果
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    row = await session.get(Exhibition, exhibition_id)
    if row is None:
        raise HTTPException(status_code=404, detail="展览不存在")
    await session.delete(row)
    await session.commit()
    audit("exhibition_delete", actor_id=_admin.id, target=exhibition_id, request=request)
    return {"deleted": True}


@router.post("", response_model=SpecialCollectionOut, status_code=201)
async def create_item(
    request: Request,
    body: SpecialCollectionCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """录入特藏条目并建立索引

    Args:
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"特藏类别必须是以下之一：{', '.join(scs.COLLECTION_TYPES)}",
        )
    item = SpecialCollectionItem(
        title=body.title,
        collection_type=body.collection_type,
        creator=body.creator,
        era=body.era,
        language=body.language,
        carrier=body.carrier,
        description=body.description,
        content=body.content,
        source_url=body.source_url,
        keywords=body.keywords,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        logger.warning("条目 %s 的特藏索引失败：%s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    # 内容写入统一记入审计
    audit("special_item_create", actor_id=_admin.id, target=item.id, request=request)
    return _to_out(item)


@router.post("/import")
async def import_special(
    request: Request,
    body: SpecialCollectionImportRequest,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """从文章或正文导入特藏资料

    Args:
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if body.url:
        try:
            text = await asyncio.to_thread(DocumentService.scrape_wechat_url, body.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        title = body.title or "特藏资料"
        source_url = body.url
    elif body.content:
        text = body.content
        title = body.title or "特藏资料"
        source_url = None
    else:
        raise HTTPException(status_code=400, detail="请提供链接或正文")

    if body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="未知的特藏类别")

    item = SpecialCollectionItem(
        title=title,
        collection_type=body.collection_type,
        creator=body.creator,
        era=body.era,
        carrier=body.carrier,
        content=text,
        source_url=source_url,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        logger.warning("条目 %s 的特藏索引失败：%s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    audit("special_item_import", actor_id=_admin.id, target=item.id, request=request)
    return {"item_id": item.id, "indexed": written > 0, "chars": len(text)}


@router.put("/{item_id}", response_model=SpecialCollectionOut)
async def update_item(
    item_id: int,
    request: Request,
    body: SpecialCollectionUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新特藏条目并重建索引与关系

    Args:
        item_id: 整数结果
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")

    if body.collection_type is not None and body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="未知的特藏类别")

    updates = body.model_dump(exclude_unset=True, exclude_none=True)
    graph_source_changed = any(
        field_name in updates and updates[field_name] != getattr(item, field_name)
        for field_name in ("title", "creator", "content")
    )
    for field_name, value in updates.items():
        setattr(item, field_name, value)
    await session.commit()
    await session.refresh(item)

    try:
        written = await asyncio.to_thread(scs.index_item, item)
    except Exception as exc:
        item.is_vectorized = False
        await session.commit()
        _invalidate_graph_stats()
        logger.exception("special collection reindex failed for %s", item.id)
        raise HTTPException(
            status_code=500,
            detail="内容已保存，但重建特藏索引失败，请稍后重试。原有索引未被破坏。",
        ) from exc

    if graph_source_changed:
        # 索引成功后再删除旧关系
        await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    counts = await _triple_counts(session, [item.id])
    # 审计挂在全部提交成功的路径上
    audit("special_item_update", actor_id=_admin.id, target=item_id, request=request)
    return _to_out(item, counts.get(item.id, 0))


@router.patch("/{item_id}/status", response_model=SpecialCollectionOut)
async def update_item_status(
    item_id: int,
    request: Request,
    body: SpecialCollectionStatusUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """归档或恢复特藏资料

    Args:
        item_id: 整数结果
        request: 请求参数
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")

    if body.status == scs.ARCHIVED_STATUS:
        if (item.status or "completed") != scs.ARCHIVED_STATUS:
            # 首次归档保存原文快照
            item.content_archive = item.content_archive or item.content
            item.archived_at = now_local_naive()
            item.archive_reason = (body.reason or "管理员归档").strip()[:200]
        item.status = scs.ARCHIVED_STATUS
    else:
        item.status = "completed"
        item.archived_at = None
        item.archive_reason = None

    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    counts = await _triple_counts(session, [item.id])
    # 审计记录可见性流转方向
    status_action = "special_item_archive" if body.status == scs.ARCHIVED_STATUS else "special_item_restore"
    audit(status_action, actor_id=_admin.id, target=item_id, request=request)
    return _to_out(item, counts.get(item.id, 0))


@router.delete("/{item_id}")
async def delete_item(
    item_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除特藏条目及其关联数据

    Args:
        item_id: 整数结果
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")

    # 被已发布展览引用时拒绝删除
    published_refs = (
        await session.execute(
            select(func.count())
            .select_from(ExhibitionStop)
            .join(Exhibition, Exhibition.id == ExhibitionStop.exhibition_id)
            .where(
                ExhibitionStop.item_id == item_id,
                Exhibition.status == "published",
            )
        )
    ).scalar() or 0
    if published_refs:
        raise HTTPException(
            status_code=409,
            detail="该资料仍被已发布展览引用，请先撤下展览或移除展项后再删除。",
        )

    item.is_vectorized = False
    await session.commit()

    try:
        await asyncio.to_thread(scs.RAGService.delete_entry_vectors, item_id, scs.SPECIAL_COLLECTION_CHROMA)
    except Exception as exc:
        # 向量删除失败时保留行并标记未索引
        logger.exception("delete special collection vectors failed")
        raise HTTPException(status_code=500, detail="删除失败，请稍后重试。") from exc

    await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id))
    await session.delete(item)
    await session.commit()
    _invalidate_graph_stats()
    # 审计仅记录已删除条目的主键
    audit("special_item_delete", actor_id=_admin.id, target=item_id, request=request)
    return {"deleted": True}


@router.get("/{item_id}", response_model=SpecialCollectionOut)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """查询特藏条目详情

    Args:
        item_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or (not is_admin(current_user) and item.status == scs.ARCHIVED_STATUS):
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    counts = await _triple_counts(session, [item.id])
    return _to_out(item, counts.get(item.id, 0))


@router.get("/{item_id}/triples", response_model=list[TripleOut])
async def item_triples(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """查询条目的三元组列表

    Args:
        item_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or (not is_admin(current_user) and item.status == scs.ARCHIVED_STATUS):
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    rows = (
        (
            await session.execute(
                select(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id).order_by(KnowledgeTriple.id)
            )
        )
        .scalars()
        .all()
    )
    return [
        TripleOut(
            id=row.id,
            subject=row.subject,
            predicate=row.predicate,
            object=row.object,
            subject_type=row.subject_type,
            object_type=row.object_type,
            confidence=row.confidence,
            source_span=row.source_span,
            item_id=row.item_id,
        )
        for row in rows
    ]


@router.get("/{item_id}/profile", response_model=ScholarProfileOut)
async def scholar_profile_endpoint(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """查询学者完整档案

    Args:
        item_id: 整数结果
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or (not is_admin(current_user) and item.status == scs.ARCHIVED_STATUS):
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    profile = await scs.scholar_profile(session, item_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="该条目不是学人档案")
    return profile


async def _run_extract_task(task_id: str, item_id: int) -> dict:
    """单条重抽关系"""
    async with async_session() as session:
        item = await session.get(SpecialCollectionItem, item_id)
        if item is None:
            raise ValueError("特藏条目不存在")
        try:
            count = await scs.rebuild_graph_for_item(session, item)
        except Exception as exc:
            logger.exception("triple extraction failed")
            raise RuntimeError("知识抽取失败，请稍后重试。") from exc
        task_service.update_progress(task_id, 90)
        _invalidate_graph_stats()
        return {"item_id": item_id, "triples": count}


@router.post(
    "/{item_id}/extract",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def extract_item(
    request: Request,
    item_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """后台重建单条特藏三元组

    Args:
        request: 请求参数
        item_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        record = task_service.start_task(
            "重抽特藏关系",
            task_service.special_extract_key(item_id),
            lambda task_id: _run_extract_task(task_id, item_id),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


async def _run_graph_rebuild_task(task_id: str, collection_type: str | None, limit: int) -> dict:
    """批量重抽关系"""
    async with async_session() as session:
        query = select(SpecialCollectionItem).where(
            or_(
                SpecialCollectionItem.status.is_(None),
                SpecialCollectionItem.status != scs.ARCHIVED_STATUS,
            )
        )
        if collection_type:
            query = query.where(SpecialCollectionItem.collection_type == collection_type)
        items = (await session.execute(query.order_by(SpecialCollectionItem.id).limit(limit))).scalars().all()

        ok = 0
        failed: list[dict] = []
        total_triples = 0
        total = len(items)
        for index, item in enumerate(items, start=1):
            try:
                total_triples += await scs.rebuild_graph_for_item(session, item)
                ok += 1
            except Exception as exc:
                logger.warning("条目 %s 的三元组抽取失败", item.id, exc_info=True)
                failed.append({"item_id": item.id, "error": _extract_error_category(exc)})
            # 逐条落进度供管理员查看
            task_service.update_progress(task_id, int(index * 100 / total) if total else 100)

        _invalidate_graph_stats()
        return {
            "items": total,
            "extracted": ok,
            "failed": len(failed),
            "errors": failed[:10],
            "triples": total_triples,
            "limit": limit,
            "generated_at": now_local_iso(),
        }


@router.post(
    "/graph/rebuild",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def rebuild_graph(
    request: Request,
    collection_type: str | None = None,
    limit: int = Query(default=500, ge=1, le=2000, description="本次最多处理多少条"),
    _admin=Depends(require_admin),
):
    """批量重建知识图谱

    Args:
        request: 请求参数
        collection_type: 参数值
        limit: 整数结果
        _admin: 参数值

    Returns:
        处理结果
    """
    rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    try:
        record = task_service.start_task(
            "重建特藏知识图谱",
            task_service.KEY_GRAPH_REBUILD,
            lambda task_id: _run_graph_rebuild_task(task_id, collection_type, limit),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)


async def _run_special_reindex_task(
    task_id: str,
    limit: int | None,
    force: bool,
    include_archived: bool,
) -> dict:
    """后台批量重建向量索引"""
    async with async_session() as session:

        def progress(done: int, total: int) -> None:
            """progress信息

            Args:
                done: 整数结果
                total: 整数结果
            """
            task_service.update_progress(task_id, int(done * 100 / total) if total else 100)

        stats = await scs.reindex_items(
            session,
            limit=limit,
            force=force,
            include_archived=include_archived,
            progress=progress,
        )
        return {**stats, "generated_at": now_local_iso()}


@router.post(
    "/reindex",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def reindex_vectors(
    limit: int | None = Query(default=None, ge=1, le=20000, description="只处理前 N 条（试跑用）"),
    force: bool = Query(default=False, description="连已标记索引过的也重做"),
    include_archived: bool = Query(
        default=False,
        description="连同归档条目一起重建；默认只处理公开可见资料",
    ),
    _admin=Depends(require_admin),
):
    """批量建立特藏向量索引

    Args:
        limit: 返回条数上限
        force: 是否强制执行
        include_archived: 是否含归档条目
        _admin: 参数值

    Returns:
        处理结果
    """
    try:
        record = task_service.start_task(
            "重建特藏语义索引",
            task_service.KEY_SPECIAL_REINDEX,
            lambda task_id: _run_special_reindex_task(task_id, limit, force, include_archived),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)

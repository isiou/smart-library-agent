"""特藏数字人文接口（Tier 2.5）。

赛题方向「（三）2 数字人文与特藏活化」：特藏整理、知识图谱、AI 辅助策展。

读写权限分开：检索面向所有读者（包括游客，特藏本来就是给读者用的），
录入、重建图谱与策展生成需要管理员。
"""

import asyncio
import logging
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from ollama import ResponseError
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
from app.utils.auth import get_current_user, get_optional_user, is_admin, require_admin
from app.utils.datetimes import as_local_iso, now_local_iso, now_local_naive
from app.utils.executors import run_rag
from app.utils.pagination import page_window
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/special-collections", tags=["special-collections"])

# 图谱统计是聚合结果，页面打开与切换 tab 会重复请求；30 秒内的短暂陈旧
# 可以接受（条目/关系变更后最迟半分钟可见），换来免掉每次 8 个聚合查询。
_GRAPH_STATS_TTL_SECONDS = 30.0
_graph_stats_cache: tuple[float, dict] | None = None
_graph_stats_lock = asyncio.Lock()


def _invalidate_graph_stats() -> None:
    """条目或三元组变化后立即失效统计，避免管理员重建后仍读到旧数字。"""
    global _graph_stats_cache
    _graph_stats_cache = None


def _extract_error_category(exc: BaseException) -> str:
    """把批量重抽的单条异常折算成任务结果数组里的短类别文案。

    异常文本可能携带异常类名、API URL 或内部路径，不进 HTTP 可见的
    `errors[].error`；原始异常由调用方 `logger.warning(..., exc_info=True)`
    落日志。按异常类型分类，不按消息文本匹配（与 knowledge.py
    `_index_error_category` 同思路，本文件独立维护）。
    """
    if isinstance(exc, (httpx.HTTPError, TimeoutError, ConnectionError, ResponseError)):
        # 模型 API 连不上、超时或返回错误响应，最终都落到这几类。
        return "模型服务不可用"
    return "三元组抽取失败"


async def _triple_counts(session: AsyncSession, item_ids: list[int]) -> dict[int, int]:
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
        # 列表卡片只展示著录信息与提要；学者正文是完整论文列表（最长 2.6 万字），
        # 把 12 条一起返回等于为首屏传输一份论文库。详情抽屉会再按 id 取全文。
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
    """特藏类别字典（供前端下拉与筛选使用）。"""
    return [{"value": k, "label": v} for k, v in scs.COLLECTION_TYPES.items()]


@router.get("/search", response_model=SpecialCollectionSearchOut)
async def search(
    request: Request,
    q: str = Query(default=""),
    collection_type: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    include_archived: bool = Query(default=False, description="仅管理员生效：包含清理后归档的条目"),
    status: str = Query(default="", description="active / archived / all（仅管理员）"),
    include_content: bool = Query(default=False, description="是否在列表里返回完整正文（默认不返回）"),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """按元数据检索特藏（结构化检索）。

    语义检索走 `/semantic`：两者分开是因为按题名/责任者精确查找与
    "找找和闽南移民有关的资料"是两种不同的需求。

    归档条目默认不出现。查询参数不能成为绕过归档的入口：非管理员传
    `include_archived=true` 也不生效。
    """
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    offset, limit = page_window(page, size)
    query = select(SpecialCollectionItem)
    # `status` 是管理端归档筛选；非管理员一律强制 active，查询参数不能成为入口。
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
    # 传模型对象而不是 `.model_dump()` 的 dict：dict 会绕过 response_model 校验，
    # 使检索接口与详情接口对同一实体的校验强度不一致。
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
    """特藏语义检索（向量 + 元数据）。

    归档条目的向量可能仍在 Chroma 里（清理脚本不删向量，回滚才能完整恢复），
    所以这里必须按 SQLite 的当前状态过滤，不能只信向量库返回。
    """
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    try:
        hits = await run_rag(scs.retrieve_special, q, top_k=top_k)
    except Exception as exc:
        logger.exception("special collection semantic search failed")
        raise HTTPException(status_code=503, detail="特藏检索服务暂时不可用，请稍后重试。") from exc

    # 归档、缺失于 SQLite、以及内容已变更但尚未重建索引的条目都不能返回。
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
    """知识图谱邻接数据（供前端力导向图渲染）。

    图谱有约 40 万条边，而单次响应上限 1000 条（默认 300）—— 浏览器渲染不了更多，
    「全量显示」本身也不可读。所以 `predicate` / `subject` / `keyword` 是必备的
    筛选手段，不是可选装饰。

    `subject` 与 `keyword` 二选一：前者是实体自我网络，后者是关键词命中的资料星形。
    同时传会返回 422，避免调用方误以为两者叠加过滤。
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
    """实体候选（按关联度排序），供「聚焦某个学者 / 机构」输入框提示。

    直接在输入框里手打全名是在赌用户记得住简繁与标点；提供候选后，
    聚焦走的是真实存在的实体名，不再出现「输入厦门大 → 空白图」。
    """
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    return [EntitySuggestionOut(**row) for row in await scs.entity_suggestions(session, q, limit=limit)]


@router.get("/graph/aliases", response_model=list[EntityAliasOut])
async def list_entity_aliases(
    q: str = Query(default="", max_length=100),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
        EntityAliasOut(id=row.id, alias=row.alias, canonical=row.canonical, kind=row.kind, note=row.note)
        for row in rows
    ]


@router.post("/graph/aliases", response_model=EntityAliasOut, status_code=201)
async def create_entity_alias(
    body: EntityAliasCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """登记一条人工别名。规则能推导的简繁/敬称差异不需要登记。"""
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
        seen: set[str] = set()
        while value in normalized and value not in seen:
            seen.add(value)
            value = normalized[value]
        return value

    # 新别名 A -> B，若 B 已经沿链指回 A，就形成环。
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
    return EntityAliasOut(id=row.id, alias=row.alias, canonical=row.canonical, kind=row.kind, note=row.note)


@router.delete("/graph/aliases/{alias_id}")
async def delete_entity_alias(
    alias_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
    # 与 /graph 一样是匿名可访问的全表聚合；没有限流时可以被反复触发。
    rate_limit.check(request, _current_user, limit=rate_limit.READ_LIMIT, scope="special_read")
    global _graph_stats_cache

    def _cached() -> dict | None:
        if _graph_stats_cache is None:
            return None
        if time.monotonic() - _graph_stats_cache[0] >= _GRAPH_STATS_TTL_SECONDS:
            return None
        return _graph_stats_cache[1]

    if (cached := _cached()) is not None:
        return GraphStatsOut(**cached)
    # 冷缓存并发时只让一个请求跑聚合，其余等待后复用结果。
    async with _graph_stats_lock:
        if (cached := _cached()) is not None:
            return GraphStatsOut(**cached)
        stats = await scs.graph_stats(session)
        _graph_stats_cache = (time.monotonic(), stats)
    return GraphStatsOut(**stats)


def _public_source_url(value) -> str | None:
    """把演示数据里的 Wikidata 标记还原成可访问的网络来源。"""
    return scs.public_source_url(value)


async def _exhibition_detail(session: AsyncSession, row: Exhibition) -> ExhibitionOut:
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
        # 归档条目的详情不再对外（保留 item_id 供前端识别展项）；
        # 展项自己的标题与说明属于策展语料，仍然展示。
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
                "is_scholar": scs.is_scholar_source(visible.source_url) if visible else False,
                "creator": visible.creator if visible else None,
                "era": visible.era if visible else None,
                "description": visible.description if visible else None,
                "source_url": _public_source_url(visible.source_url) if visible else None,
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
    """展线列表。

    公开端只返回已发布展线；草稿与归档的「存在性」本身也不应泄露，
    所以非管理员传 `include_unpublished` / `status` 都不生效。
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
    """一条展线，展项按动线顺序返回，并带上藏品元数据。

    非管理员读取草稿返回 404 而不是 403：403 会泄露「这条展线存在」。
    """
    row = await session.get(Exhibition, exhibition_id)
    if row is None or (not is_admin(current_user) and (row.status or "published") != "published"):
        raise HTTPException(status_code=404, detail="展览不存在")
    return await _exhibition_detail(session, row)


async def _run_curation_task(task_id: str, body: CurationRequest, user_id: int | None) -> dict:
    """策展生成的后台执行：整条展线落库后返回详情。"""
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
            # 不在这里记日志：`task_service._run_task` 会对同一异常记一次
            # （含完整 traceback），协程再记一遍就是双重日志（BE-15）。
            # RuntimeError 转换保留 —— 它决定任务记录里 error 字段的文案。
            raise RuntimeError("策展生成失败，请稍后重试。") from exc

        if exhibition is None:
            raise ValueError("没有可用于策展的特藏资料，或模型输出无法解析。请先录入特藏资料后重试。")
        task_service.update_progress(task_id, 90)
        # 审计（SE-01）：创建在后台任务里完成，这里拿得到真实展线主键；
        # 后台任务没有请求上下文，IP 记为 "-"。只记主键，不记主题与叙事。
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
    """AI 辅助虚拟策展：主题 + 语义化描述 → 完整展线草稿。

    生成一次 8–20 秒且真实计费，改由后台任务执行，端点立即返回 202 + task_id；
    草稿 id 在任务结果里。同一时间只允许一条策展任务（key=`curation`）。
    """
    # require_admin 内部就是登录 + 管理员校验并返回当前用户，无需再挂
    # get_current_user 拿一份相同对象（CT-13）。
    rate_limit.check(request, _admin, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
    if body.collection_type and body.collection_type not in scs.COLLECTION_TYPES:
        raise HTTPException(status_code=422, detail="未知的特藏类别")
    # 先取出主键：请求 session 在响应后关闭，后台任务里不能再碰请求的 ORM 对象。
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
    """更新策展元数据与展项（管理员）。"""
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
    # 审计（SE-01）：只记动作与主键，不记叙事与展项内容。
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
    """状态管理：草稿 / 已发布 / 已归档。"""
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
    # 审计（SE-01）：发布是对外可见的敏感流转，撤下与归档同样入审计；
    # 动作名直接表达流转方向，不再带 detail。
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
    """删除展线及其展项（管理员）。"""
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
        logger.warning("Special collection indexing failed for %s: %s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    # 审计（SE-01）：面向学生的内容写入统一入审计；只记主键，不记正文与提要。
    audit("special_item_create", actor_id=_admin.id, target=item.id, request=request)
    return _to_out(item)


@router.post("/import")
async def import_special(
    request: Request,
    body: SpecialCollectionImportRequest,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """导入特藏资料：从公众号文章抓取，或直接粘贴正文。

    复用通用知识库的抓取与清洗管线（含 SSRF 校验与非文章内容检测），
    因为特藏资料的来源形态和普通资料是一样的。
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
        logger.warning("Special collection indexing failed for %s: %s", item.id, exc)
        written = 0

    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    # SE-01：单条导入同样是面向学生的内容写入，与 special_item_create 同型记审计。
    # 这个端点一次只导一条，target 记新条目主键比恒为 1 的“条数”可回溯。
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
        # 旧关系引用的是旧原文；等索引成功后再删除，失败路径保留旧图谱。
        await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
    item.is_vectorized = written > 0
    await session.commit()
    await session.refresh(item)
    _invalidate_graph_stats()
    counts = await _triple_counts(session, [item.id])
    # 审计（SE-01）：挂在全部提交成功之后的返回路径上，失败路径（500）不计。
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
    """管理员归档 / 恢复特藏资料。

    归档保留正文、三元组与向量：清理脚本与回滚都依赖这一点。恢复只改状态，
    不重写正文；如果恢复后仍未建立索引，卡片会提示并可通过「重建关系」补齐。
    """
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")

    if body.status == scs.ARCHIVED_STATUS:
        if (item.status or "completed") != scs.ARCHIVED_STATUS:
            # 首次归档保存原文快照；已经归档过的条目不覆盖更早的快照。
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
    # 审计（SE-01）：归档 / 恢复是可见性流转，方向写进动作名；不记归档理由。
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
    item = (
        await session.execute(select(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="特藏条目不存在")

    # 已发布展览仍引用该资料时拒绝删除：外键是 SET NULL，删完展项会变成空壳。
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

    # 顺序：先把「未索引」标记落库（commit），再删 Chroma 向量，最后删三元组与行。
    #
    # 向量删除在 DB 事务之外、不可回滚，标记必须先落地。反过来（先删向量再删行）时，
    # 若随后的 commit 失败或进程被杀，会留下「行还在、is_vectorized=True、库里零向量」
    # ——管理页宣称已索引而检索已静默缺失。标记先落地后，最坏情况只剩孤儿向量
    # （`/admin/indexes/status` 的 orphan_vectors 可见），或「行在且明确标 False」
    # （重删与重建都能收敛）；注意三元组必须与行同事务删除，保持原子。
    item.is_vectorized = False
    await session.commit()

    try:
        await asyncio.to_thread(scs.RAGService.delete_entry_vectors, item_id, scs.SPECIAL_COLLECTION_CHROMA)
    except Exception as exc:
        # 向量没删掉、行保留且已标 False：不谎称已索引，管理员重试删除即可收敛。
        logger.exception("delete special collection vectors failed")
        raise HTTPException(status_code=500, detail="删除失败，请稍后重试。") from exc

    await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item_id))
    await session.delete(item)
    await session.commit()
    _invalidate_graph_stats()
    # 审计（SE-01）：行已删除，只有主键可记；正文与向量删除失败会在上面先抛 500。
    audit("special_item_delete", actor_id=_admin.id, target=item_id, request=request)
    return {"deleted": True}


@router.get("/{item_id}", response_model=SpecialCollectionOut)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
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
    """学者的完整档案：论文列表、期刊分布、机构，以及同机构的其他学人。

    论文从 `content` 确定性解析（不是 AI 生成）—— 学人档案的正文每行就是一篇论文。
    同机构学人来自 `任职于` 三元组，是数据里真实存在的关系。
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or (not is_admin(current_user) and item.status == scs.ARCHIVED_STATUS):
        raise HTTPException(status_code=404, detail="特藏条目不存在")
    profile = await scs.scholar_profile(session, item_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="该条目不是学人档案")
    return profile


async def _run_extract_task(task_id: str, item_id: int) -> dict:
    """单条特藏重抽关系；失败时保留旧三元组（由服务层保证）。"""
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
    """对该特藏资料运行知识抽取，重建它的三元组。

    抽取会替换而不是追加，否则重复运行会累积近似重复的关系。
    这里是付费模型调用（学人档案除外），改由后台任务执行并立即返回 202。
    条目不存在仍在受理前报 404；同一条目单飞，不同条目可并行。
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
    """批量重抽关系：逐条处理，单条失败不中断整批。"""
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
                # 结果数组只放短类别文案：异常文本可能带类名、URL 或内部路径，
                # 随任务结果回传给前端等于把内部细节泄出去（BE-03）。
                logger.warning("triple extraction failed for item %s", item.id, exc_info=True)
                failed.append({"item_id": item.id, "error": _extract_error_category(exc)})
            # 逐条落进度，管理员能看到还剩多少；分批提交由服务层自己控制。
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
    current_user=Depends(get_current_user),
    _admin=Depends(require_admin),
):
    """批量重建知识图谱（仅活跃条目，逐条处理，失败不中断整批）。

    导入的学人档案走确定性规则；其余条目才调用模型。归档条目不参与重建，
    避免一次按钮触发上万次付费调用。模型解析失败的条目保留原三元组。

    一批最多 2000 条、每条 8–20 秒，同步等待必然超时，所以改为后台任务：
    端点返回 202 + task_id，执行结果（成功/失败条数与错误样本）在任务结果里。
    """
    rate_limit.check(request, current_user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")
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
    async with async_session() as session:

        def progress(done: int, total: int) -> None:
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
    "/reindex", response_model=TaskAcceptedOut, status_code=202, responses={409: {"model": TaskConflictOut}}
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
    """批量建立特藏向量索引（管理员），返回 202 + task_id。

    导入不会自动建立索引 —— `import_lib_data.py` 只写 SQLite 行并把
    `is_vectorized` 置为 False。这个入口负责活跃条目的批量嵌入；归档向量默认
    保持原样，只有显式传 `include_archived=true` 才处理（“重建全部”清空集合时）。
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

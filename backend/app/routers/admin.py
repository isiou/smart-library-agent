"""管理端统计与资源维护端点"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ONLINE_DATA_ENABLED
from app.database.models import (
    Book,
    BorrowingRecord,
    ChatSession,
    KnowledgeEntry,
    Location,
    Regulation,
    User,
)
from app.database.session import async_session, get_session
from app.schemas.admin import (
    AdminStatsOut,
    BookAdminListResponse,
    BookAdminResponse,
    BookCreate,
    BookUpdate,
    BorrowingAdminListResponse,
    BorrowingAdminResponse,
    IndexCleanResult,
    IndexJobOut,
    IndexRebuildAllRequest,
    IndexStatusResponse,
    LocationAdminResponse,
    ResetPasswordRequest,
    UserAdminListResponse,
    UserAdminResponse,
    UserCreate,
    UserUpdate,
)
from app.schemas.tasks import BackgroundTaskOut, TaskAcceptedOut, TaskConflictOut
from app.services import book_search_service as bss
from app.services import index_admin_service as index_admin
from app.services import task_service
from app.services.catalog_highlight_service import sync_all
from app.utils.audit import audit
from app.utils.auth import get_password_hash, require_admin
from app.utils.datetimes import now_local_naive
from app.utils.pagination import page_window


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _book_integrity_error(exc: IntegrityError) -> HTTPException:
    """将图书写库约束错误转换为 HTTP 错误"""
    message = str(getattr(exc, "orig", exc))
    logger.warning("图书写入违反数据库约束 %s", message)
    if "UNIQUE" in message:
        return HTTPException(status_code=409, detail="marc_no 已被另一本图书占用，请换一个记录号")
    return HTTPException(status_code=422, detail="图书字段不合法或关联位置不存在，请检查后重试")


# 统计概览


@router.get("/stats", response_model=AdminStatsOut)
async def get_stats(session: AsyncSession = Depends(get_session), _admin=Depends(require_admin)):
    """查询系统资源数量概览

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    total_books = (await session.execute(select(func.count(Book.id)))).scalar()
    total_regulations = (await session.execute(select(func.count(Regulation.id)))).scalar()
    total_knowledge = (await session.execute(select(func.count(KnowledgeEntry.id)))).scalar()
    total_sessions = (await session.execute(select(func.count(ChatSession.id)))).scalar()
    total_users = (await session.execute(select(func.count(User.id)))).scalar()
    active_borrowing = (
        await session.execute(
            select(func.count(BorrowingRecord.id)).where(BorrowingRecord.status == "borrowed")
        )
    ).scalar()

    return {
        "total_books": total_books or 0,
        "total_regulations": total_regulations or 0,
        "total_knowledge": total_knowledge or 0,
        "total_sessions": total_sessions or 0,
        "total_users": total_users or 0,
        "active_borrowing": active_borrowing or 0,
    }


# 索引管理


@router.get("/indexes/status", response_model=IndexStatusResponse)
async def index_status(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询三类向量集合的统一状态

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    return await index_admin.collect_status(session)


@router.post("/indexes/rebuild-all", response_model=IndexJobOut)
async def rebuild_all_indexes(
    body: IndexRebuildAllRequest,
    request: Request,
    _admin=Depends(require_admin),
):
    """后台清空并重建向量集合

    Args:
        body: 参数值
        request: 请求参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if body.confirm != "REBUILD_ALL_INDEXES":
        raise HTTPException(status_code=422, detail="缺少重建全部索引的确认标记")
    keys = [index_admin.KNOWLEDGE, index_admin.REGULATIONS]
    if body.include_special:
        keys.append(index_admin.SPECIAL)
    try:
        job = index_admin.start_rebuild(keys, purge=True)
    except index_admin.IndexJobBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # 记录破坏性重建操作的审计信息
    audit(
        "admin_indexes_rebuild_all",
        actor_id=_admin.id,
        target=job["id"],
        request=request,
        detail=f"collections={','.join(keys)} purge=true",
    )
    return job


@router.post("/indexes/{collection}/rebuild", response_model=IndexJobOut)
async def rebuild_index(
    collection: str,
    request: Request,
    _admin=Depends(require_admin),
):
    """逐条重建单个集合的索引

    Args:
        collection: 文本结果
        request: 请求参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    try:
        job = index_admin.start_rebuild([collection], purge=False)
    except index_admin.IndexJobBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit(
        "admin_indexes_rebuild",
        actor_id=_admin.id,
        target=job["id"],
        request=request,
        detail=f"collection={collection} purge=false",
    )
    return job


@router.get("/indexes/jobs/{job_id}", response_model=IndexJobOut)
async def index_job(
    job_id: str,
    _admin=Depends(require_admin),
):
    """轮询后台索引任务进度

    Args:
        job_id: 文本结果
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    job = index_admin.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="索引任务不存在或已过期")
    return job


@router.post("/indexes/clean-orphans", response_model=IndexCleanResult)
async def clean_orphan_vectors(
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除数据库中已不存在条目的向量

    Args:
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    try:
        result = await index_admin.clean_orphan_vectors(session)
    except index_admin.IndexJobBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit(
        "admin_indexes_clean_orphans",
        actor_id=_admin.id,
        target=result["deleted"],
        request=request,
        detail=f"deleted={result['deleted']}",
    )
    return result


# 热门与推荐快照
async def _run_catalog_highlights_refresh(task_id: str) -> list[dict]:
    """重新抓取热门榜与官网书单"""
    async with async_session() as session:
        results = await sync_all(session)
        task_service.update_progress(task_id, 90)
        return [row.model_dump(mode="json") for row in results]


@router.post(
    "/catalog/highlights/refresh",
    response_model=TaskAcceptedOut,
    status_code=202,
    responses={409: {"model": TaskConflictOut}},
)
async def refresh_catalog_highlights(request: Request, _admin=Depends(require_admin)):
    """后台刷新热门与推荐快照

    Args:
        request: 请求参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    if not ONLINE_DATA_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="在线数据模式已关闭，无法刷新热门榜与书单；可在配置中将 ONLINE_DATA_MODE 设为 on 后重试",
        )
    try:
        record = task_service.start_task(
            "刷新热门与书单",
            task_service.KEY_CATALOG_HIGHLIGHTS,
            _run_catalog_highlights_refresh,
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    # 记录对外可见的快照刷新操作
    audit(
        "admin_catalog_highlights_refresh",
        actor_id=_admin.id,
        target=record.id,
        request=request,
    )
    return task_service.accepted(record)


# 长任务状态
@router.get("/tasks", response_model=list[BackgroundTaskOut])
async def list_background_tasks(
    active: bool = Query(default=False, description="只返回 pending / running 的任务"),
    _admin=Depends(require_admin),
):
    """列出最近的进程内长任务

    Args:
        active: 布尔结果
        _admin: 参数值

    Returns:
        处理结果
    """
    return task_service.list_tasks(active_only=active)


@router.get("/tasks/{task_id}", response_model=BackgroundTaskOut)
async def get_background_task(task_id: str, _admin=Depends(require_admin)):
    """查询单个长任务状态

    Args:
        task_id: 文本结果
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    task = task_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return task


# 图书管理
@router.get("/locations", response_model=list[LocationAdminResponse])
async def list_locations(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """查询馆藏位置选项

    Args:
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    rows = (
        await session.execute(select(Location).order_by(Location.floor, Location.section, Location.shelf))
    ).scalars()
    return list(rows)


@router.get("/books", response_model=BookAdminListResponse)
async def list_books(
    q: str = Query(default="", description="书名、作者、ISBN、索书号或书目记录号"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """分页查询图书

    Args:
        q: 检索词
        page: 页码
        size: 每页条数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    keyword = q.strip()
    if keyword:
        offset, limit = page_window(page, size)
        books, total = await bss.search_page(session, keyword, offset=offset, limit=limit)
        return BookAdminListResponse(items=list(books), total=total, page=page, size=size)

    offset, limit = page_window(page, size)
    total = (await session.execute(select(func.count(Book.id)))).scalar() or 0
    result = await session.execute(select(Book).order_by(Book.id.desc()).offset(offset).limit(limit))
    return BookAdminListResponse(items=list(result.scalars().all()), total=total, page=page, size=size)


@router.post("/books", response_model=BookAdminResponse, status_code=201)
async def create_book(
    body: BookCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """新增图书

    Args:
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        _book_integrity_error: 异常情形
    """
    book = Book(**body.model_dump())
    session.add(book)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _book_integrity_error(exc) from exc
    await session.refresh(book)
    return book


@router.put("/books/{book_id}", response_model=BookAdminResponse)
async def update_book(
    book_id: int,
    body: BookUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新图书字段

    Args:
        book_id: 整数结果
        body: 参数值
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
        _book_integrity_error: 异常情形
    """
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="图书不存在")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None and k != "location_id":
            continue
        setattr(book, k, v)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _book_integrity_error(exc) from exc
    await session.refresh(book)
    return book


@router.delete("/books/{book_id}")
async def delete_book(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除图书

    Args:
        book_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="图书不存在")

    # 有借阅记录时主动拒绝删除
    borrowed = (
        await session.execute(
            select(func.count(BorrowingRecord.id)).where(BorrowingRecord.book_id == book_id)
        )
    ).scalar() or 0
    if borrowed:
        raise HTTPException(
            status_code=409,
            detail=f"该图书有 {borrowed} 条借阅记录，无法删除。请先处理借阅记录。",
        )

    await session.delete(book)
    await session.commit()
    return {"deleted": True}


# 用户管理
@router.get("/users", response_model=UserAdminListResponse)
async def list_users(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """分页查询用户列表

    Args:
        page: 整数结果
        size: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    offset, limit = page_window(page, size)
    total = (await session.execute(select(func.count(User.id)))).scalar() or 0
    result = await session.execute(select(User).order_by(User.id.desc()).offset(offset).limit(limit))
    return UserAdminListResponse(items=list(result.scalars().all()), total=total, page=page, size=size)


@router.post("/users", response_model=UserAdminResponse, status_code=201)
async def create_user(
    body: UserCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """新建用户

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
    existing = (
        await session.execute(select(User).where(User.username == body.username))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="用户名已存在")

    user = User(
        username=body.username,
        password_hash=await asyncio.to_thread(get_password_hash, body.password),
        full_name=body.full_name,
        role=body.role,
        department=body.department,
        major=body.major,
        grade=body.grade,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发冲突时按预期返回 409
        await session.rollback()
        raise HTTPException(status_code=409, detail="用户名已存在") from exc
    await session.refresh(user)
    audit("admin_user_create", actor_id=_admin.id, target=user.id, request=request)
    return user


@router.put("/users/{user_id}", response_model=UserAdminResponse)
async def update_user(
    user_id: int,
    body: UserUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新用户资料与角色

    Args:
        user_id: 整数结果
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.role == "admin" and body.role is not None and body.role != "admin":
        admins = (
            await session.execute(select(func.count(User.id)).where(User.role == "admin"))
        ).scalar() or 0
        if admins <= 1:
            raise HTTPException(status_code=400, detail="不能降级最后一个管理员")
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "role" and v is None:
            continue
        setattr(user, k, v)
    await session.commit()
    await session.refresh(user)
    audit("admin_user_update", actor_id=_admin.id, target=user.id, request=request)
    return user


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: int,
    body: ResetPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重置用户密码并使令牌失效

    Args:
        user_id: 整数结果
        body: 参数值
        request: 请求参数
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.password_hash = await asyncio.to_thread(get_password_hash, body.new_password)
    user.token_version = int(user.token_version or 0) + 1
    await session.commit()
    audit(
        "admin_password_reset",
        actor_id=_admin.id,
        target=user.id,
        request=request,
        detail=f"token_version={user.token_version}",
    )
    return {"status": "password_reset"}


# 借阅管理


@router.get("/borrowing", response_model=BorrowingAdminListResponse)
async def list_borrowing(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """分页查询借阅记录

    Args:
        page: 整数结果
        size: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果
    """
    offset, limit = page_window(page, size)
    total = (await session.execute(select(func.count(BorrowingRecord.id)))).scalar() or 0
    result = await session.execute(
        select(
            BorrowingRecord.id,
            BorrowingRecord.borrowed_at,
            BorrowingRecord.due_date,
            BorrowingRecord.returned_at,
            BorrowingRecord.status,
            Book.title.label("book_title"),
            User.full_name.label("user_name"),
        )
        .join(Book, BorrowingRecord.book_id == Book.id)
        .join(User, BorrowingRecord.user_id == User.id)
        .order_by(BorrowingRecord.borrowed_at.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.all()
    return BorrowingAdminListResponse(
        items=[
            BorrowingAdminResponse(
                id=row.id,
                user_name=row.user_name,
                book_title=row.book_title,
                borrowed_at=row.borrowed_at,
                due_date=row.due_date.isoformat(),
                returned_at=row.returned_at,
                status=row.status,
            )
            for row in rows
        ],
        total=total,
        page=page,
        size=size,
    )


@router.post("/borrowing/{record_id}/return")
async def return_book(
    record_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """办理还书并释放图书

    Args:
        record_id: 整数结果
        session: 会话参数
        _admin: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await session.execute(select(BorrowingRecord).where(BorrowingRecord.id == record_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="借阅记录不存在")
    if record.status not in {"borrowed", "overdue"}:
        # 资源状态冲突返回 409
        raise HTTPException(status_code=409, detail="该图书当前不在借出状态")

    now = now_local_naive()
    record.returned_at = now
    library_today = now.date()
    if record.due_date and library_today > record.due_date:
        record.status = "returned_late"
    else:
        record.status = "returned"

    book = (await session.execute(select(Book).where(Book.id == record.book_id))).scalar_one_or_none()
    if book is not None:
        # 仅无其他在借记录时清空图书状态
        still_out = (
            await session.execute(
                select(func.count(BorrowingRecord.id)).where(
                    BorrowingRecord.book_id == record.book_id,
                    BorrowingRecord.id != record.id,
                    BorrowingRecord.status.in_(("borrowed", "overdue")),
                )
            )
        ).scalar() or 0
        if not still_out:
            book.status = "available"

    await session.commit()
    return {
        "status": record.status,
        "record_id": record_id,
        "book_status": book.status if book else None,
    }

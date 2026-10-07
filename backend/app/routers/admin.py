"""管理端接口：统计概览、图书 / 用户 / 借阅管理。

`/api/v1/admin` 下的**每个端点都要求管理员**（`Depends(require_admin)`，
检查 `user.role == "admin"`）。这里的操作直接改动业务数据，其中重置密码与
还书带有不可撤销的副作用，逐条写在各自的 docstring 里。
"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    ChatSession,
    KnowledgeEntry,
    Regulation,
    User,
)
from app.database.session import get_session
from app.schemas.admin import (
    BookAdminResponse,
    BookCreate,
    BookUpdate,
    BorrowingAdminResponse,
    ResetPasswordRequest,
    UserAdminResponse,
    UserCreate,
    UserUpdate,
)
from app.utils.auth import get_password_hash, require_admin


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


# ==================== 统计概览 ====================


@router.get("/stats")
async def get_stats(session: AsyncSession = Depends(get_session), _admin=Depends(require_admin)):
    """概览统计：图书 / 规章 / 知识条目 / 会话 / 用户 / 在借数量。需管理员；只读。"""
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


# ==================== 图书管理 ====================


@router.get("/books", response_model=list[BookAdminResponse])
async def list_books(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """图书分页列表（按 id 倒序，最新在前）。需管理员；只读。"""
    result = await session.execute(
        select(Book).order_by(Book.id.desc()).offset((page - 1) * size).limit(size)
    )
    return result.scalars().all()


@router.post("/books", response_model=BookAdminResponse, status_code=201)
async def create_book(
    body: BookCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """新增图书。需管理员；只写数据库，不建立向量索引。"""
    book = Book(**body.model_dump())
    session.add(book)
    await session.commit()
    await session.refresh(book)
    return book


@router.put("/books/{book_id}", response_model=BookAdminResponse)
async def update_book(
    book_id: int,
    body: BookUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新图书字段，不存在时 404。需管理员。

    未提交的字段保持原值；提交空串的 `marc_no` / `call_no` 归一为 None 后同样保持原值
    （`marc_no` 是唯一列，空串会与另一条空串相撞）。
    """
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    # exclude_none：显式传 JSON null 曾经被照写下去，触发 NOT NULL 的
    # IntegrityError（500）或响应校验错误。把 null 当作「保持原值」，
    # 与 regulations.py / knowledge.py 既有的 `if body.x is not None` 写法一致。
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(book, k, v)
    await session.commit()
    await session.refresh(book)
    return book


@router.delete("/books/{book_id}")
async def delete_book(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """删除图书，不存在时 404。需管理员。

    该书存在借阅记录时返回 409 并拒绝删除（不让外键失败变成 500）。
    """
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    # 这里主动拒绝，而不是让外键失败变成 500。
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


# ==================== 用户管理 ====================


@router.get("/users", response_model=list[UserAdminResponse])
async def list_users(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """用户分页列表（按 id 升序）。需管理员；只读，不返回密码哈希。"""
    result = await session.execute(select(User).order_by(User.id).offset((page - 1) * size).limit(size))
    return result.scalars().all()


@router.post("/users", response_model=UserAdminResponse, status_code=201)
async def create_user(
    body: UserCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """新建用户。需管理员；密码经 bcrypt 哈希后入库，用户名已存在返回 409。"""
    existing = (
        await session.execute(select(User).where(User.username == body.username))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Username already exists")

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
        # 并发创建时抢输了（上面的预检做不到原子）。按预期报 409，而不是 500。
        await session.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from exc
    await session.refresh(user)
    return user


@router.put("/users/{user_id}", response_model=UserAdminResponse)
async def update_user(
    user_id: int,
    body: UserUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """更新用户资料与角色，不存在时 404。需管理员。

    未提交或为 null 的字段保持原值；这里**不能改密码**，改密码走
    `POST /admin/users/{id}/reset-password`。
    """
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    for k, v in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(user, k, v)
    await session.commit()
    await session.refresh(user)
    return user


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: int,
    body: ResetPasswordRequest,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重置指定用户的登录密码，不存在时 404。需管理员。

    **副作用**：覆盖 `password_hash`，该用户原密码立即失效（不校验原密码，也不
    使已签发的 token 失效）。
    """
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.password_hash = await asyncio.to_thread(get_password_hash, body.new_password)
    await session.commit()
    return {"status": "password_reset"}


# ==================== 借阅管理 ====================


@router.get("/borrowing", response_model=list[BorrowingAdminResponse])
async def list_borrowing(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """借阅记录分页列表（按借出时间倒序），带书名与借阅人姓名。需管理员；只读。"""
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
        .offset((page - 1) * size)
        .limit(size)
    )
    rows = result.all()
    return [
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
    ]


@router.post("/borrowing/{record_id}/return")
async def return_book(
    record_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """办理还书，记录不存在时 404、已归还时 400。需管理员。

    **副作用**：写 `returned_at`，状态改为 `returned` 或 `returned_late`
    （按东八区当天与应还日期比较）；该书没有其他在借记录时把 `Book.status`
    置回 `available`。
    """
    result = await session.execute(select(BorrowingRecord).where(BorrowingRecord.id == record_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    if record.status != "borrowed":
        raise HTTPException(status_code=400, detail="Book is not currently borrowed")

    from datetime import UTC, datetime, timedelta, timezone

    now = datetime.now(UTC)
    record.returned_at = now
    library_today = now.astimezone(timezone(timedelta(hours=8))).date()
    if record.due_date and library_today > record.due_date:
        record.status = "returned_late"
    else:
        record.status = "returned"

    # 同时把书释放出来。此前没有任何地方重置 Book.status，已归还的书会永远停在
    # "borrowed"，`GET /books/{id}` 也就一直报它不可借。
    book = (await session.execute(select(Book).where(Book.id == record.book_id))).scalar_one_or_none()
    if book is not None:
        # 只有当这本书没有别的在借记录时才清空。
        still_out = (
            await session.execute(
                select(func.count(BorrowingRecord.id)).where(
                    BorrowingRecord.book_id == record.book_id,
                    BorrowingRecord.id != record.id,
                    BorrowingRecord.status == "borrowed",
                )
            )
        ).scalar() or 0
        if not still_out:
            book.status = "available"

    await session.commit()
    return {"status": record.status, "record_id": record_id, "book_status": book.status if book else None}

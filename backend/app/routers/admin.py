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


# ==================== Stats ====================


@router.get("/stats")
async def get_stats(session: AsyncSession = Depends(get_session), _admin=Depends(require_admin)):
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


# ==================== Books CRUD ====================


@router.get("/books", response_model=list[BookAdminResponse])
async def list_books(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    # exclude_none: an explicit JSON null used to be written through and blew up
    # as a NOT NULL IntegrityError (500) or a response-validation error. Treat
    # null as "leave unchanged", matching regulations.py / knowledge.py which
    # already guard with `if body.x is not None`.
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
    result = await session.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    # Refuse rather than letting the foreign key fail as a 500.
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


# ==================== User management ====================


@router.get("/users", response_model=list[UserAdminResponse])
async def list_users(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    result = await session.execute(select(User).order_by(User.id).offset((page - 1) * size).limit(size))
    return result.scalars().all()


@router.post("/users", response_model=UserAdminResponse, status_code=201)
async def create_user(
    body: UserCreate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
        # Lost a race against a concurrent create (the pre-check above cannot be
        # atomic). Report the intended 409 instead of a 500.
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
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.password_hash = await asyncio.to_thread(get_password_hash, body.new_password)
    await session.commit()
    return {"status": "password_reset"}


# ==================== Borrowing management ====================


@router.get("/borrowing", response_model=list[BorrowingAdminResponse])
async def list_borrowing(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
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
    result = await session.execute(select(BorrowingRecord).where(BorrowingRecord.id == record_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    if record.status != "borrowed":
        raise HTTPException(status_code=400, detail="Book is not currently borrowed")

    from datetime import UTC, datetime

    # Lateness is judged in UTC against a naive local Date column, which can score
    # a return made late in the local evening as on-time (or vice versa).
    now = datetime.now(UTC)
    record.returned_at = now
    if record.due_date and now.date() > record.due_date:
        record.status = "returned_late"
    else:
        record.status = "returned"

    # Also free the book. Nothing anywhere reset Book.status, so a returned book
    # stayed "borrowed" forever and GET /books/{id} kept reporting it unavailable.
    book = (await session.execute(select(Book).where(Book.id == record.book_id))).scalar_one_or_none()
    if book is not None:
        # Only clear it if no other open borrowing still references this book.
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

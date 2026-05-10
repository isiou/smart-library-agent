from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import escape_like
from app.database.models import Book
from app.database.session import get_session
from app.schemas.book import BookResponse, BookSearchResult, LocationResponse
from app.utils.auth import get_current_user, get_optional_user

router = APIRouter(prefix="/api/v1/books", tags=["books"])


@router.get("/search", response_model=BookSearchResult)
async def search_books(
    q: str = Query(default="", description="Search query"),
    author: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    query = select(Book).options(joinedload(Book.location))
    count_query = select(func.count(Book.id))

    if q:
        filter_expr = or_(
            Book.title.like(f"%{escape_like(q)}%", escape="\\"),
            Book.author.like(f"%{escape_like(q)}%", escape="\\"),
            Book.isbn.like(f"%{escape_like(q)}%", escape="\\"),
        )
        query = query.where(filter_expr)
        count_query = count_query.where(filter_expr)
    if author:
        query = query.where(Book.author.like(f"%{escape_like(author)}%", escape="\\"))
        count_query = count_query.where(
            Book.author.like(f"%{escape_like(author)}%", escape="\\")
        )
    if category:
        query = query.where(Book.category == category)
        count_query = count_query.where(Book.category == category)

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(Book.title).offset((page - 1) * size).limit(size)
    result = await session.execute(query)
    books = result.unique().scalars().all()

    items = []
    for b in books:
        loc = None
        if b.location:
            loc = LocationResponse(
                id=b.location.id,
                floor=b.location.floor,
                section=b.location.section,
                shelf=b.location.shelf,
                description=b.location.description,
            )
        items.append(
            BookResponse(
                id=b.id,
                title=b.title,
                author=b.author,
                isbn=b.isbn,
                publisher=b.publisher,
                category=b.category,
                description=b.description,
                status=b.status,
                location=loc,
                created_at=b.created_at,
            )
        )

    return BookSearchResult(items=items, total=total)


@router.get("/{book_id}", response_model=BookResponse)
async def get_book(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    result = await session.execute(
        select(Book).options(joinedload(Book.location)).where(Book.id == book_id)
    )
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    loc = None
    if book.location:
        loc = LocationResponse(
            id=book.location.id,
            floor=book.location.floor,
            section=book.location.section,
            shelf=book.location.shelf,
            description=book.location.description,
        )

    return BookResponse(
        id=book.id,
        title=book.title,
        author=book.author,
        isbn=book.isbn,
        publisher=book.publisher,
        category=book.category,
        description=book.description,
        status=book.status,
        location=loc,
        created_at=book.created_at,
    )


@router.get("/{book_id}/location", response_model=LocationResponse)
async def get_book_location(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_current_user),
):
    result = await session.execute(
        select(Book).options(joinedload(Book.location)).where(Book.id == book_id)
    )
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    if not book.location:
        raise HTTPException(status_code=404, detail="Location not found")

    return LocationResponse(
        id=book.location.id,
        floor=book.location.floor,
        section=book.location.section,
        shelf=book.location.shelf,
        description=book.location.description,
    )

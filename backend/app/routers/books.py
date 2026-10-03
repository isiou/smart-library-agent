from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import get_session
from app.schemas.book import BookResponse, BookSearchResult, LocationResponse
from app.tools.common import format_location
from app.utils.auth import get_optional_user
from app.utils.sql import escape_like


router = APIRouter(prefix="/api/v1/books", tags=["books"])


def _to_response(book: Book) -> BookResponse:
    """Serialise a book, including a usable shelf address.

    The imported catalog (453k rows) has **no** ``Location`` row, so the response
    carries ``shelf_address`` derived from the call number — Chinese libraries shelve
    by call number, so that *is* the shelf address. Same rule as
    ``app/tools/common.format_location``; without it the UI showed "未录入" for the
    entire real catalog.
    """
    location = None
    if book.location:
        location = LocationResponse(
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
        call_no=book.call_no,
        marc_no=book.marc_no,
        shelf_address=format_location(book.location, book.call_no),
        location=location,
        created_at=book.created_at,
    )


@router.get("/search", response_model=BookSearchResult)
async def search_books(
    q: str = Query(default="", description="Search query (title / author / ISBN / call number)"),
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
        pattern = f"%{escape_like(q)}%"
        # call_no / marc_no are included because the imported catalog carries them and
        # readers search by call number. The chat tool already supported this; the HTTP
        # route did not, so the web UI returned 0 hits for a call-number query.
        filter_expr = or_(
            Book.title.like(pattern, escape="\\"),
            Book.author.like(pattern, escape="\\"),
            Book.isbn.like(pattern, escape="\\"),
            Book.call_no.like(pattern, escape="\\"),
            Book.marc_no.like(pattern, escape="\\"),
        )
        query = query.where(filter_expr)
        count_query = count_query.where(filter_expr)
    if author:
        query = query.where(Book.author.like(f"%{escape_like(author)}%", escape="\\"))
        count_query = count_query.where(Book.author.like(f"%{escape_like(author)}%", escape="\\"))
    if category:
        query = query.where(Book.category == category)
        count_query = count_query.where(Book.category == category)

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(Book.title).offset((page - 1) * size).limit(size)
    result = await session.execute(query)
    books = result.unique().scalars().all()

    return BookSearchResult(items=[_to_response(b) for b in books], total=total)


@router.get("/{book_id}", response_model=BookResponse)
async def get_book(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    result = await session.execute(select(Book).options(joinedload(Book.location)).where(Book.id == book_id))
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    return _to_response(book)


@router.get("/{book_id}/location", response_model=LocationResponse)
async def get_book_location(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """Shelf location for a book.

    Books without a ``Location`` row (the whole imported catalog) are answered with a
    synthetic entry carrying the call number rather than a 404 — the frontend needs
    *something* to show, and the call number is genuinely where the book sits.
    """
    result = await session.execute(select(Book).options(joinedload(Book.location)).where(Book.id == book_id))
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    if book.location:
        return LocationResponse(
            id=book.location.id,
            floor=book.location.floor,
            section=book.location.section,
            shelf=book.location.shelf,
            description=book.location.description,
        )

    if book.call_no:
        return LocationResponse(
            id=0,
            floor=0,
            section=book.call_no,
            shelf="按索书号排架",
            description=f"《{book.title}》按索书号 {book.call_no} 排架（该书目无独立架位记录）",
        )

    raise HTTPException(status_code=404, detail="Location not found")

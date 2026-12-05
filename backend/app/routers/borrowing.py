"""当前登录用户借阅记录端点"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book, BorrowingRecord, User
from app.database.session import get_session
from app.schemas.borrowing import BorrowingRecordResponse
from app.utils.auth import get_current_user
from app.utils.datetimes import as_local_iso


router = APIRouter(prefix="/api/v1/borrowing", tags=["borrowing"])


@router.get("/my", response_model=list[BorrowingRecordResponse])
async def my_borrowing(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """获取当前登录用户的借阅记录

    Args:
        current_user: 参数值
        session: 会话参数

    Returns:
        处理结果
    """
    result = await session.execute(
        select(
            BorrowingRecord.id,
            BorrowingRecord.borrowed_at,
            BorrowingRecord.due_date,
            BorrowingRecord.returned_at,
            BorrowingRecord.status,
            Book.title.label("book_title"),
            Book.author.label("book_author"),
            Book.category.label("book_category"),
        )
        .join(Book, BorrowingRecord.book_id == Book.id)
        .where(BorrowingRecord.user_id == current_user.id)
        .order_by(BorrowingRecord.borrowed_at.desc())
    )
    rows = result.all()
    return [
        BorrowingRecordResponse(
            id=row.id,
            book_title=row.book_title,
            book_author=row.book_author,
            book_category=row.book_category,
            borrowed_at=as_local_iso(row.borrowed_at),
            due_date=row.due_date.isoformat(),
            returned_at=as_local_iso(row.returned_at),
            status=row.status,
        )
        for row in rows
    ]

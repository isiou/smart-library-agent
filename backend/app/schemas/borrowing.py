"""借阅记录的响应模型。"""

from pydantic import BaseModel


class BorrowingRecordResponse(BaseModel):
    id: int
    book_title: str
    book_author: str | None = None
    book_category: str | None = None
    borrowed_at: str  # ISO datetime
    due_date: str  # ISO date
    returned_at: str | None = None  # ISO datetime, null = still borrowed
    status: str  # "borrowed" | "returned" | "overdue"

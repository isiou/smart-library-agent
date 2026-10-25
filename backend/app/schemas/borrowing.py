"""借阅记录的响应模型。"""

from pydantic import BaseModel


class BorrowingRecordResponse(BaseModel):
    id: int
    book_title: str
    book_author: str | None = None
    book_category: str | None = None
    borrowed_at: str  # ISO 时间字符串
    due_date: str  # ISO 日期字符串
    returned_at: str | None = None  # ISO 时间字符串；null 表示仍在借
    status: str  # 取值：borrowed / returned / overdue

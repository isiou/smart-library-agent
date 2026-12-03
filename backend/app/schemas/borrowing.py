"""借阅记录响应模型"""

from pydantic import BaseModel


class BorrowingRecordResponse(BaseModel):
    """单条借阅流水响应"""

    id: int
    book_title: str
    book_author: str | None = None
    book_category: str | None = None
    borrowed_at: str  # 借出 ISO 时间字符串
    due_date: str  # 应还 ISO 日期字符串
    returned_at: str | None = None  # 归还 ISO 时间字符串（在借为 None）
    status: str

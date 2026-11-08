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
    # 取值：borrowed / returned / returned_late / overdue。入库只写 borrowed、
    # returned、returned_late（归还时按是否逾期决定后两者）；overdue 不入库，
    # 是「status=borrowed 且 due_date 早于今天（北京时间）」的派生展示值，
    # 读者页与管理页都经 utils 派生，见 frontend/src/utils/borrowing.js。
    status: str

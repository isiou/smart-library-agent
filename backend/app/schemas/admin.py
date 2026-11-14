"""管理端书目、用户与借阅的请求与响应模型（含口令字节上限校验）。"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetimeOptional
from app.utils.auth import MAX_PASSWORD_BYTES


# 系统认得的角色。
ALLOWED_ROLES = ("admin", "student", "teacher")
BOOK_STATUSES = ("available", "borrowed", "reserved")


def _validate_password(v: str) -> str:
    """按 UTF-8 字节数拒绝 bcrypt 处理不了的口令长度。"""
    if len(v.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"密码过长：不能超过 {MAX_PASSWORD_BYTES} 字节"
            f"（中文等非 ASCII 字符每个占 3 字节，当前 {len(v.encode('utf-8'))} 字节）"
        )
    return v


def _validate_role(v: str | None) -> str | None:
    """校验角色取值，None 表示未提交。"""
    if v is not None and v not in ALLOWED_ROLES:
        raise ValueError(f"role must be one of {', '.join(ALLOWED_ROLES)}")
    return v


# 概览统计
class AdminStatsOut(BaseModel):
    """管理端概览的六个计数。"""

    total_books: int
    total_regulations: int
    total_knowledge: int
    total_sessions: int
    total_users: int
    active_borrowing: int


# 书目管理
class _BookIdentifierFields(BaseModel):
    """索书号与书目记录号，空串归一为 None 以避开唯一索引冲突。"""

    marc_no: str | None = Field(None, max_length=40)
    call_no: str | None = Field(None, max_length=60)

    @field_validator("marc_no", "call_no")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        """空白编号归一为 None。"""
        text = (v or "").strip()
        return text or None


class BookCreate(_BookIdentifierFields):
    """新增图书的请求体。"""

    title: str = Field(..., min_length=1, max_length=200)
    author: str | None = Field(None, max_length=100)
    isbn: str | None = Field(None, max_length=20)
    publisher: str | None = Field(None, max_length=100)
    category: str | None = Field(None, max_length=50)
    description: str | None = None
    location_id: int | None = None
    status: str = "available"

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        """校验图书状态取值。"""
        if v not in BOOK_STATUSES:
            raise ValueError(f"status must be one of {', '.join(BOOK_STATUSES)}")
        return v


class BookUpdate(_BookIdentifierFields):
    """更新图书的请求体，未提交字段保持原值。"""

    title: str | None = Field(None, min_length=1, max_length=200)
    author: str | None = Field(None, max_length=100)
    isbn: str | None = Field(None, max_length=20)
    publisher: str | None = Field(None, max_length=100)
    category: str | None = Field(None, max_length=50)
    description: str | None = None
    location_id: int | None = None
    status: str | None = None

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str | None) -> str | None:
        """校验图书状态取值，允许为空。"""
        if v is not None and v not in BOOK_STATUSES:
            raise ValueError(f"status must be one of {', '.join(BOOK_STATUSES)}")
        return v


class BookAdminResponse(BaseModel):
    """管理端的一条图书响应。"""

    id: int
    title: str
    author: str | None = None
    isbn: str | None = None
    marc_no: str | None = None
    call_no: str | None = None
    publisher: str | None = None
    category: str | None = None
    status: str
    location_id: int | None = None
    created_at: LocalDatetimeOptional = None
    updated_at: LocalDatetimeOptional = None

    model_config = {"from_attributes": True}


class BookAdminListResponse(BaseModel):
    """管理端图书分页列表。"""

    items: list[BookAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class LocationAdminResponse(BaseModel):
    """管理端的一处馆藏架位。"""

    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


# 用户管理
class UserCreate(BaseModel):
    """新建用户的请求体。"""

    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=6)
    full_name: str | None = Field(None, max_length=100)
    role: str = "student"
    department: str | None = Field(None, max_length=100)
    major: str | None = Field(None, max_length=100)
    grade: str | None = Field(None, max_length=20)

    _check_password = field_validator("password")(_validate_password)
    _check_role = field_validator("role")(_validate_role)


class UserUpdate(BaseModel):
    """更新用户资料与角色的请求体。"""

    full_name: str | None = Field(None, max_length=100)
    role: str | None = None
    department: str | None = Field(None, max_length=100)
    major: str | None = Field(None, max_length=100)
    grade: str | None = Field(None, max_length=20)

    _check_role = field_validator("role")(_validate_role)


class UserAdminResponse(BaseModel):
    """管理端的一位用户响应，不含密码哈希。"""

    id: int
    username: str
    full_name: str | None = None
    role: str
    department: str | None = None
    major: str | None = None
    grade: str | None = None
    created_at: LocalDatetimeOptional = None

    model_config = {"from_attributes": True}


class UserAdminListResponse(BaseModel):
    """管理端用户分页列表。"""

    items: list[UserAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class ResetPasswordRequest(BaseModel):
    """管理员重置密码的请求体。"""

    new_password: str = Field(..., min_length=6)

    _check_password = field_validator("new_password")(_validate_password)


# 借阅管理
class BorrowingAdminResponse(BaseModel):
    """管理端的一条借阅记录。"""

    id: int
    user_name: str | None = None
    book_title: str
    borrowed_at: LocalDatetimeOptional = None
    due_date: str
    returned_at: LocalDatetimeOptional = None
    status: str

    model_config = {"from_attributes": True}


class BorrowingAdminListResponse(BaseModel):
    """管理端借阅分页列表。"""

    items: list[BorrowingAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


# 索引管理
class IndexCollectionStatus(BaseModel):
    """一个向量集合的索引健康状态。"""

    key: str
    label: str
    description: str
    total: int
    indexed: int
    unindexed: int
    indexable: int
    empty_entries: int
    public: int | None = None
    public_indexed: int | None = None
    archived: int | None = None
    vector_count: int
    vector_entries: int
    orphan_vectors: int
    orphan_entry_sample: list[str] = Field(default_factory=list)
    missing_entries: int
    missing_entry_sample: list[int] = Field(default_factory=list)
    public_vectors: int | None = None
    archived_vectors: int | None = None
    health: str
    health_label: str
    note: str = ""
    error: str | None = None


class IndexSummary(BaseModel):
    """全部集合的索引汇总计数。"""

    total: int
    indexed: int
    unindexed: int
    vectors: int
    orphan_vectors: int
    missing_entries: int


class IndexJobOut(BaseModel):
    """一个后台索引任务的状态。"""

    id: str
    status: str
    action: str
    collections: list[str]
    purge: bool
    total: int
    done: int
    current: str
    phase: str
    started_at: str
    finished_at: str | None = None
    results: list[dict] = Field(default_factory=list)
    error: str | None = None
    purged_vectors: int = 0


class IndexStatusResponse(BaseModel):
    """索引管理页的完整状态响应。"""

    collections: list[IndexCollectionStatus]
    summary: IndexSummary
    active_job: IndexJobOut | None = None
    last_job: IndexJobOut | None = None
    generated_at: str


class IndexRebuildAllRequest(BaseModel):
    """重建全部索引的请求体。"""

    include_special: bool = False
    # 防止误触的显式确认；前端确认框会带上这个固定串。
    confirm: str = ""


class IndexCleanCollectionResult(BaseModel):
    """一个集合的孤儿清理结果。"""

    key: str
    label: str
    orphan_vectors: int
    deleted: int
    orphan_entry_sample: list[str] = Field(default_factory=list)
    error: str | None = None


class IndexCleanResult(BaseModel):
    """孤儿向量清理的汇总结果。"""

    deleted: int
    collections: list[IndexCleanCollectionResult]
    generated_at: str

"""管理端书目、用户与借阅的请求/响应模型（含口令字节上限校验）。"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetimeOptional
from app.utils.auth import MAX_PASSWORD_BYTES


# 系统认得的角色。原先是自由字符串，于是打错一个字母就得到一个「角色名没有意义」的
# 账号（例如 superadmin 并不是 admin，却也不等于任何受权限保护的类别）。
ALLOWED_ROLES = ("admin", "student", "teacher")
BOOK_STATUSES = ("available", "borrowed", "reserved")


def _validate_password(v: str) -> str:
    """拒绝 bcrypt 处理不了的口令长度。

    bcrypt 5.x 在超过 72 字节时抛 `ValueError` 而不是截断，于是登录（与建号）上
    表现为一个未处理的 500；而且它只在「用户名确实存在」时才崩，等于泄露了账号存在性。
    这里按字节数校验：中文等非 ASCII 字符每个占 3 字节。
    """
    if len(v.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"密码过长：不能超过 {MAX_PASSWORD_BYTES} 字节"
            f"（中文等非 ASCII 字符每个占 3 字节，当前 {len(v.encode('utf-8'))} 字节）"
        )
    return v


def _validate_role(v: str | None) -> str | None:
    if v is not None and v not in ALLOWED_ROLES:
        raise ValueError(f"role must be one of {', '.join(ALLOWED_ROLES)}")
    return v


# 概览统计
class AdminStatsOut(BaseModel):
    """管理端概览的六个计数。

    字段名与 `GET /api/v1/admin/stats` 现有返回键逐字一致，纯声明，不改响应内容。
    """

    total_books: int
    total_regulations: int
    total_knowledge: int
    total_sessions: int
    total_users: int
    active_borrowing: int


# 书目管理
class _BookIdentifierFields(BaseModel):
    """索书号与书目记录号，创建与更新共用这一段。

    缺了它们，管理端新增的书无法通过 `search_books` 的编号检索命中 ——
    而那正是 45 万册导入馆藏唯一的精确检索入口。

    `marc_no` 是唯一列，而 SQLite 把空串当作真实值：两条空串会撞唯一索引，
    两条 NULL 不会。所以空串必须统一归一为 None。
    回归绊线：这段校验曾只写在 `BookCreate` 上，更新路径
    PUT /admin/books/{id} 因此能把空串写进唯一列。
    """

    marc_no: str | None = Field(None, max_length=40)
    call_no: str | None = Field(None, max_length=60)

    @field_validator("marc_no", "call_no")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        text = (v or "").strip()
        return text or None


class BookCreate(_BookIdentifierFields):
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
        if v not in BOOK_STATUSES:
            raise ValueError(f"status must be one of {', '.join(BOOK_STATUSES)}")
        return v


class BookUpdate(_BookIdentifierFields):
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
        if v is not None and v not in BOOK_STATUSES:
            raise ValueError(f"status must be one of {', '.join(BOOK_STATUSES)}")
        return v


class BookAdminResponse(BaseModel):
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
    items: list[BookAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class LocationAdminResponse(BaseModel):
    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


# 用户管理
class UserCreate(BaseModel):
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
    full_name: str | None = Field(None, max_length=100)
    role: str | None = None
    department: str | None = Field(None, max_length=100)
    major: str | None = Field(None, max_length=100)
    grade: str | None = Field(None, max_length=20)

    _check_role = field_validator("role")(_validate_role)


class UserAdminResponse(BaseModel):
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
    items: list[UserAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=6)

    _check_password = field_validator("new_password")(_validate_password)


# 借阅管理
class BorrowingAdminResponse(BaseModel):
    id: int
    user_name: str | None = None
    book_title: str
    borrowed_at: LocalDatetimeOptional = None
    due_date: str
    returned_at: LocalDatetimeOptional = None
    status: str

    model_config = {"from_attributes": True}


class BorrowingAdminListResponse(BaseModel):
    items: list[BorrowingAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


# 索引管理
class IndexCollectionStatus(BaseModel):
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
    total: int
    indexed: int
    unindexed: int
    vectors: int
    orphan_vectors: int
    missing_entries: int


class IndexJobOut(BaseModel):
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
    collections: list[IndexCollectionStatus]
    summary: IndexSummary
    active_job: IndexJobOut | None = None
    last_job: IndexJobOut | None = None
    generated_at: str


class IndexRebuildAllRequest(BaseModel):
    include_special: bool = False
    # 防止误触的显式确认；前端确认框会带上这个固定串。
    confirm: str = ""


class IndexCleanCollectionResult(BaseModel):
    key: str
    label: str
    orphan_vectors: int
    deleted: int
    orphan_entry_sample: list[str] = Field(default_factory=list)
    error: str | None = None


class IndexCleanResult(BaseModel):
    deleted: int
    collections: list[IndexCleanCollectionResult]
    generated_at: str

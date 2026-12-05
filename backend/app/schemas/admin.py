"""管理端书目、用户与借阅请求及响应模型"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.datetimes import LocalDatetimeOptional
from app.utils.auth import MAX_PASSWORD_BYTES


# 允许的用户角色与图书状态枚举
ALLOWED_ROLES = ("admin", "student", "teacher")
BOOK_STATUSES = ("available", "borrowed", "reserved")


def _validate_password(v: str) -> str:
    """校验明文密码 UTF-8 字节长度不超过 bcrypt 上限"""
    if len(v.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"密码过长：不能超过 {MAX_PASSWORD_BYTES} 字节"
            f"（中文等非 ASCII 字符每个占 3 字节，当前 {len(v.encode('utf-8'))} 字节）"
        )
    return v


def _validate_role(v: str | None) -> str | None:
    """校验用户角色枚举取值"""
    if v is not None and v not in ALLOWED_ROLES:
        raise ValueError(f"角色必须是以下之一：{'、'.join(ALLOWED_ROLES)}")
    return v


# 概览统计模型
class AdminStatsOut(BaseModel):
    """管理端系统概览计数"""

    total_books: int
    total_regulations: int
    total_knowledge: int
    total_sessions: int
    total_users: int
    active_borrowing: int


# 书目管理模型
class _BookIdentifierFields(BaseModel):
    """书目控制号与索书号字段归一化基类"""

    marc_no: str | None = Field(None, max_length=40)
    call_no: str | None = Field(None, max_length=60)

    @field_validator("marc_no", "call_no")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        """将空白标识字符串归一化为 None

        Args:
            v: 参数值

        Returns:
            处理结果
        """
        text = (v or "").strip()
        return text or None


class BookCreate(_BookIdentifierFields):
    """新增图书请求体"""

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
        """校验图书借阅状态枚举值

        Args:
            v: 文本结果

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        if v not in BOOK_STATUSES:
            raise ValueError(f"图书状态必须是以下之一：{'、'.join(BOOK_STATUSES)}")
        return v


class BookUpdate(_BookIdentifierFields):
    """更新图书请求体"""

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
        """校验可选图书借阅状态枚举值

        Args:
            v: 参数值

        Returns:
            处理结果

        Raises:
            ValueError: 异常情形
        """
        if v is not None and v not in BOOK_STATUSES:
            raise ValueError(f"图书状态必须是以下之一：{'、'.join(BOOK_STATUSES)}")
        return v


class BookAdminResponse(BaseModel):
    """管理端图书响应模型"""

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
    """管理端图书分页列表响应"""

    items: list[BookAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class LocationAdminResponse(BaseModel):
    """管理端馆藏架位响应"""

    id: int
    floor: int
    section: str
    shelf: str
    description: str | None = None

    model_config = {"from_attributes": True}


# 用户管理模型
class UserCreate(BaseModel):
    """新建用户请求体"""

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
    """更新用户资料与角色请求体"""

    full_name: str | None = Field(None, max_length=100)
    role: str | None = None
    department: str | None = Field(None, max_length=100)
    major: str | None = Field(None, max_length=100)
    grade: str | None = Field(None, max_length=20)

    _check_role = field_validator("role")(_validate_role)


class UserAdminResponse(BaseModel):
    """管理端用户响应模型"""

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
    """管理端用户分页列表响应"""

    items: list[UserAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


class ResetPasswordRequest(BaseModel):
    """管理员重置密码请求体"""

    new_password: str = Field(..., min_length=6)

    _check_password = field_validator("new_password")(_validate_password)


# 借阅管理模型
class BorrowingAdminResponse(BaseModel):
    """管理端借阅记录响应"""

    id: int
    user_name: str | None = None
    book_title: str
    borrowed_at: LocalDatetimeOptional = None
    due_date: str
    returned_at: LocalDatetimeOptional = None
    status: str

    model_config = {"from_attributes": True}


class BorrowingAdminListResponse(BaseModel):
    """管理端借阅分页列表响应"""

    items: list[BorrowingAdminResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 50


# 索引管理模型
class IndexCollectionStatus(BaseModel):
    """向量集合索引健康状态"""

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
    """全部集合索引汇总统计"""

    total: int
    indexed: int
    unindexed: int
    vectors: int
    orphan_vectors: int
    missing_entries: int


class IndexJobOut(BaseModel):
    """后台索引任务状态"""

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
    """索引管理页完整状态响应"""

    collections: list[IndexCollectionStatus]
    summary: IndexSummary
    active_job: IndexJobOut | None = None
    last_job: IndexJobOut | None = None
    generated_at: str


class IndexRebuildAllRequest(BaseModel):
    """全量重建索引请求体"""

    include_special: bool = False
    # 二次确认固定口令字符串
    confirm: str = ""


class IndexCleanCollectionResult(BaseModel):
    """单集合孤儿向量清理结果"""

    key: str
    label: str
    orphan_vectors: int
    deleted: int
    orphan_entry_sample: list[str] = Field(default_factory=list)
    error: str | None = None


class IndexCleanResult(BaseModel):
    """孤儿向量清理汇总结果"""

    deleted: int
    collections: list[IndexCleanCollectionResult]
    generated_at: str

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.utils.auth import MAX_PASSWORD_BYTES


# Roles the system understands. Was a free-form string, so a typo produced an
# account whose effective role is meaningless (e.g. "superadmin" is not admin).
ALLOWED_ROLES = ("admin", "student", "teacher")
BOOK_STATUSES = ("available", "borrowed", "reserved")


def _validate_password(v: str) -> str:
    """Reject passwords bcrypt cannot handle.

    bcrypt 5.x raises ``ValueError`` above 72 bytes rather than truncating, which
    surfaced as an unhandled 500 on login (and on user creation). It also leaked
    account existence, because the crash only happened for usernames that exist.
    Counting *bytes* matters: CJK characters take three each.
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


# --- Book CRUD ---
class BookCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    author: str | None = Field(None, max_length=100)
    isbn: str | None = Field(None, max_length=20)
    # 索书号与书目记录号。缺了它们，管理端新增的书无法通过 `search_books` 的
    # 编号检索命中 —— 而那正是 45 万册导入馆藏唯一的精确检索入口。
    marc_no: str | None = Field(None, max_length=40)
    call_no: str | None = Field(None, max_length=60)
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

    @field_validator("marc_no", "call_no")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        """An untouched form field posts "", which would break the unique index.

        `marc_no` is UNIQUE, and SQLite treats the empty string as a real value —
        so two books saved with a blank field would collide where two NULLs would not.
        """
        text = (v or "").strip()
        return text or None


class BookUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    author: str | None = Field(None, max_length=100)
    isbn: str | None = Field(None, max_length=20)
    marc_no: str | None = Field(None, max_length=40)
    call_no: str | None = Field(None, max_length=60)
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
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


# --- User management ---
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
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=6)

    _check_password = field_validator("new_password")(_validate_password)


# --- Borrowing admin ---
class BorrowingAdminResponse(BaseModel):
    id: int
    user_name: str | None = None
    book_title: str
    borrowed_at: datetime | None = None
    due_date: str
    returned_at: datetime | None = None
    status: str

    model_config = {"from_attributes": True}

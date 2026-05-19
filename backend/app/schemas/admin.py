from datetime import datetime

from pydantic import BaseModel, Field, field_validator


# --- Book CRUD ---
class BookCreate(BaseModel):
    title: str
    author: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    category: str | None = None
    description: str | None = None
    location_id: int | None = None
    status: str = "available"

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        if v not in ("available", "borrowed", "reserved"):
            raise ValueError("status must be available, borrowed, or reserved")
        return v


class BookUpdate(BaseModel):
    title: str | None = None
    author: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    category: str | None = None
    description: str | None = None
    location_id: int | None = None
    status: str | None = None

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str | None) -> str | None:
        if v is not None and v not in ("available", "borrowed", "reserved"):
            raise ValueError("status must be available, borrowed, or reserved")
        return v


class BookAdminResponse(BaseModel):
    id: int
    title: str
    author: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    category: str | None = None
    status: str
    location_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


# --- User management ---
class UserCreate(BaseModel):
    username: str
    password: str = Field(..., min_length=6)
    full_name: str | None = None
    role: str = "student"
    department: str | None = None
    major: str | None = None
    grade: str | None = None


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: str | None = None
    department: str | None = None
    major: str | None = None
    grade: str | None = None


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

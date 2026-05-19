import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


# 用户表
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    password_hash = Column(String(200), nullable=False)
    full_name = Column(String(100))
    role = Column(String(20), default="student")
    department = Column(String(100))
    major = Column(String(100))
    grade = Column(String(20))
    preferences = Column(JSON)
    created_at = Column(DateTime, default=func.now())

    sessions = relationship("ChatSession", back_populates="user")
    borrowing_records = relationship("BorrowingRecord", back_populates="user")
    preference_tags = relationship("UserPreferenceTag", back_populates="user")
    recommendation_records = relationship("RecommendationRecord", back_populates="user")
    memory_entries = relationship("UserMemoryEntry", back_populates="user")


# 图书馆藏书位置表
class Location(Base):
    __tablename__ = "locations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    floor = Column(Integer, nullable=False)
    section = Column(String(50), nullable=False)
    shelf = Column(String(20), nullable=False)
    description = Column(String(200))

    books = relationship("Book", back_populates="location")


# 图书表
class Book(Base):
    __tablename__ = "books"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    author = Column(String(100))
    isbn = Column(String(20), index=True)
    publisher = Column(String(100))
    category = Column(String(50), index=True)
    description = Column(Text)
    location_id = Column(Integer, ForeignKey("locations.id"))
    status = Column(String(20), default="available")

    __table_args__ = (
        CheckConstraint(
            status.in_(["available", "borrowed", "reserved"]),
            name="ck_book_status",
        ),
    )
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    location = relationship("Location", back_populates="books")
    borrowing_records = relationship("BorrowingRecord", back_populates="book")


# 规章制度表
class Regulation(Base):
    __tablename__ = "regulations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    effective_date = Column(Date)
    is_vectorized = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())


# 知识库条目表
class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    source = Column(String(20), nullable=False)
    source_url = Column(String(500))
    is_vectorized = Column(Boolean, default=False)
    status = Column(String(20), default="completed")  # processing / completed / failed
    vectorization_version = Column(
        Integer, default=0
    )  # 0=旧格式(chunk), 1=新格式(单向量)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())


# 常见问答表
class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    title = Column(String(200))
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="sessions")
    messages = relationship(
        "ChatMessage",
        back_populates="session",
        order_by="ChatMessage.created_at",
        cascade="all, delete-orphan",
    )


# 聊天消息表
class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id"), index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    tools_used = Column(Text)
    retrieved_docs = Column(Text)
    created_at = Column(DateTime, default=func.now())

    session = relationship("ChatSession", back_populates="messages")


# 借阅记录表
class BorrowingRecord(Base):
    __tablename__ = "borrowing_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    book_id = Column(Integer, ForeignKey("books.id"), nullable=False)
    borrowed_at = Column(DateTime, default=func.now())
    returned_at = Column(DateTime, nullable=True)
    due_date = Column(Date, nullable=False)
    status = Column(String(20), default="borrowed")

    __table_args__ = (
        CheckConstraint(
            status.in_(["borrowed", "returned", "returned_late", "overdue"]),
            name="ck_borrow_status",
        ),
    )

    user = relationship("User", back_populates="borrowing_records")
    book = relationship("Book", back_populates="borrowing_records")


# 用户偏好标签表（带权重，随时间学习）
class UserPreferenceTag(Base):
    __tablename__ = "user_preference_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tag = Column(String(50), nullable=False)
    weight = Column(Integer, default=1)
    source = Column(
        String(30), default="chat"
    )  # explicit, borrowing, chat, interaction
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("user_id", "tag", name="uq_user_tag"),)

    user = relationship("User", back_populates="preference_tags")


# 推荐记录表（含接受跟踪）
class RecommendationRecord(Base):
    __tablename__ = "recommendation_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    query_context = Column(String(500))
    keywords_used = Column(JSON)
    recommended_books = Column(JSON)
    accepted = Column(Boolean, nullable=True)
    created_at = Column(DateTime, default=func.now())

    user = relationship("User", back_populates="recommendation_records")


# LangGraph Store 存储后端
class UserMemoryEntry(Base):
    __tablename__ = "user_memory_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    namespace = Column(String(200), nullable=False)
    key = Column(String(200), nullable=False)
    value = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "namespace", "key", name="uq_user_memory_ns_key"),
    )

    user = relationship("User", back_populates="memory_entries")

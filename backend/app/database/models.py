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
    community_memberships = relationship("CommunityMember", back_populates="user")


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
    # 图书馆系统的书目记录号（开放数据中的 ID 列）。
    # 既是 online 模式下 marc_no 的本地对应物，也是导入时的幂等键。
    marc_no = Column(String(64), unique=True, index=True)
    # 索书号（排架号），如 I247.55/286。馆员与读者实际用来找书的就是它。
    call_no = Column(String(64), index=True)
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
    vectorization_version = Column(Integer, default=0)  # 0=旧格式(chunk), 1=新格式(单向量)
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
    # Structured RAG citations: [{index, title, score, entry_id, source, category}]
    sources = Column(JSON)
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
    source = Column(String(30), default="chat")  # explicit, borrowing, chat, interaction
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

    __table_args__ = (UniqueConstraint("user_id", "namespace", "key", name="uq_user_memory_ns_key"),)

    user = relationship("User", back_populates="memory_entries")


# ============================================================
# 特藏数字人文（闽南地方文献 / 红树学人档案 / 语言文化资料）
# ============================================================


class SpecialCollectionItem(Base):
    """一条特藏资源。

    Separate from ``KnowledgeEntry`` on purpose: 特藏 has provenance (creator /
    era / language / holding) that the general knowledge base does not model, and
    it feeds the knowledge graph and virtual exhibitions.
    """

    __tablename__ = "special_collection_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    # minnan (闽南地方文献) / hongshu (红树学人档案) / language (语言文化) / other
    collection_type = Column(String(30), nullable=False, default="other", index=True)
    creator = Column(String(120))
    era = Column(String(60))
    language = Column(String(40), default="zh")
    # 载体形态：古籍 / 手稿 / 拓片 / 照片 / 口述史 / 期刊 …
    carrier = Column(String(40))
    description = Column(Text)
    content = Column(Text)
    source_url = Column(String(500))
    keywords = Column(JSON)
    is_vectorized = Column(Boolean, default=False)
    status = Column(String(20), default="completed")
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    triples = relationship("KnowledgeTriple", back_populates="item", cascade="all, delete-orphan")
    exhibition_stops = relationship("ExhibitionStop", back_populates="item")


class KnowledgeTriple(Base):
    """A (subject, predicate, object) fact extracted from 特藏 text.

    Stored relationally rather than in a graph DB: the corpus is small, SQLite is
    already the only database here, and the frontend only needs an adjacency list
    to draw the graph.
    """

    __tablename__ = "knowledge_triples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(Integer, ForeignKey("special_collection_items.id", ondelete="CASCADE"), index=True)
    subject = Column(String(200), nullable=False, index=True)
    predicate = Column(String(80), nullable=False)
    object = Column(String(200), nullable=False, index=True)
    # person / place / org / work / event / time / concept
    subject_type = Column(String(30), default="concept")
    object_type = Column(String(30), default="concept")
    confidence = Column(String(10), default="medium")
    # 原文依据，便于溯源（评审很在意"可溯源"）
    source_span = Column(Text)
    created_at = Column(DateTime, default=func.now())

    item = relationship("SpecialCollectionItem", back_populates="triples")


class Exhibition(Base):
    """AI 辅助生成的虚拟策展（展线大纲）。"""

    __tablename__ = "exhibitions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    theme = Column(String(200))
    narrative = Column(Text)
    # [{item_id, title, caption, order}]
    stops = Column(JSON)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.now())

    stop_rows = relationship("ExhibitionStop", back_populates="exhibition", cascade="all, delete-orphan")


class ExhibitionStop(Base):
    """A single station on an exhibition route."""

    __tablename__ = "exhibition_stops"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exhibition_id = Column(
        Integer, ForeignKey("exhibitions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id = Column(Integer, ForeignKey("special_collection_items.id", ondelete="SET NULL"))
    order_index = Column(Integer, default=0)
    title = Column(String(200))
    caption = Column(Text)

    exhibition = relationship("Exhibition", back_populates="stop_rows")
    item = relationship("SpecialCollectionItem", back_populates="exhibition_stops")


# ============================================================
# 阅读推广 / 社群
# ============================================================


class ReadingPromotion(Base):
    """AIGC 阅读推广产出（书评 / 荐书文案 / 活动策划）。"""

    __tablename__ = "reading_promotions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # review / recommendation / activity
    kind = Column(String(20), nullable=False, index=True)
    book_title = Column(String(200))
    title = Column(String(300))
    content = Column(Text, nullable=False)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.now())


class CommunityGroup(Base):
    """学习社群：由兴趣图谱聚类得到。"""

    __tablename__ = "community_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    theme = Column(String(200))
    keywords = Column(JSON)
    member_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    members = relationship("CommunityMember", back_populates="group", cascade="all, delete-orphan")


class CommunityMember(Base):
    """A user's affinity to a community."""

    __tablename__ = "community_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(
        Integer, ForeignKey("community_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # 0..1 cosine similarity between the user's interest vector and the group centroid
    affinity = Column(String(10))
    created_at = Column(DateTime, default=func.now())

    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_community_member"),)

    group = relationship("CommunityGroup", back_populates="members")
    user = relationship("User", back_populates="community_memberships")


class CollectionInsight(Base):
    """馆藏管理智能体产出的一条洞察（采购建议 / 数据侧盘点）。"""

    __tablename__ = "collection_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # purchase / idle / duplicate / category_gap
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=func.now())


# ============================================================
# 空间维度（大赛四大维度之一：空间）
#
# 这些表来自图书馆开放数据的空间类数据集。与读者行为数据不同，空间数据是
# **分布级**的：我们关心「哪个区域 / 哪个时段 / 哪个院系」，而不是「某个人」。
# 这一点很重要——开放数据里的读者标识是匿名化占位值（56,817 行只有 5,183 个
# 唯一 ID，78.1% 对应多个院系），所以任何 per-user 结论都不可信；而聚合到
# 楼层 / 区域 / 时段 / 院系之后，结论是可靠的。
#
# 因此这些表里的 `student_id` / `reader_id` **只用于去重与计数**，
# 绝不能被当作真实身份，也不应该据此产出面向个人的服务推荐。
# ============================================================


class SeatReservation(Base):
    """座位预约记录（图书馆座位系统）。

    数据源：座位系统数据/座位预约.csv，49,466 行，GBK 编码。
    学号字段带尾随制表符，导入时必须 strip。
    """

    __tablename__ = "seat_reservations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 匿名化占位标识，仅用于去重/计数，不代表真实身份。
    student_id = Column(String(40), index=True)
    floor = Column(String(10), index=True)
    area = Column(String(20), index=True)  # 北 / 南 / 东 / 西
    seat_no = Column(String(20))  # 北25
    reserve_date = Column(Date, index=True)
    time_slot = Column(String(20), index=True)  # 07:00-12:00 / 12:00-18:00 / 18:00-23:00
    # 签退 / 超时签退 / 释放
    status = Column(String(20), index=True)
    reserved_at = Column(DateTime)
    # 签到与签退在源数据里是同一列，无法拆分，故整体保留。
    checkin_out_at = Column(DateTime)
    created_at = Column(DateTime, default=func.now())


class StudyRoomReservation(Base):
    """研讨室预约记录。

    数据源：研讨室数据/研讨室预约.xlsx，工作表「签到记录」，17,430 条记录。
    注意首行是合并单元格伪表头（值「预约记录」），真实表头在其下一行。
    """

    __tablename__ = "study_room_reservations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    term = Column(String(20), index=True)  # 学期代码 20171
    account = Column(String(40), index=True)  # 预约人账号（匿名化）
    members = Column(Text)  # 逗号分隔的组员账号
    member_count = Column(Integer, default=1)  # 组员数 + 1（预约人自己）
    room = Column(String(60), index=True)  # 图书馆307室
    time_slot = Column(String(30))  # 20:00-22:00
    reserve_date = Column(Date, index=True)
    created_at = Column(DateTime, default=func.now())


class GateAccess(Base):
    """门禁刷卡明细（每次刷卡一行）。

    数据源：门禁刷卡数据/门禁刷卡.xlsx，168,068 行。
    这是**唯一带真实时间戳**的空间数据集（精确到毫秒），因此人流分析全部基于它。
    """

    __tablename__ = "gate_accesses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)  # 匿名化占位标识
    gender = Column(String(4))
    accessed_at = Column(DateTime, index=True)
    gate = Column(String(20), index=True)  # 1号通道 … 4号通道
    department = Column(String(80), index=True)
    created_at = Column(DateTime, default=func.now())


class GateVisitCount(Base):
    """门禁入馆人次（每人一条累计值）。

    数据源：门禁入馆数据/门禁入馆人次.xlsx，56,817 行。
    与 GateAccess 的区别：这是**累计到馆次数**的汇总表，没有时间维度，
    因此只能用来识别重度使用者与院系分布，不能做时段分析。
    """

    __tablename__ = "gate_visit_counts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)
    department = Column(String(80), index=True)
    visit_count = Column(Integer, default=0, index=True)
    created_at = Column(DateTime, default=func.now())


class SpaceInsight(Base):
    """空间维度洞察（与 CollectionInsight 并列，但面向空间改造决策）。

    由 `space_service.analyze_space_usage()` 聚合产出，全部是分布级结论。
    """

    __tablename__ = "space_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # peak_hours / area_imbalance / timeout_rate / room_utilization / gate_flow
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=func.now())


class AiAnalysis(Base):
    """AI 解读层的缓存。

    设计约束（这条很重要）：**事实由确定性计算产出，AI 只写解读**。
    数字永远来自 SQL 聚合，LLM 只是把已经算准的数字讲成人话 ——
    所以幻觉没有藏身之处，输出里的数字还要和输入做回填校验。

    缓存键是 ``(scope, subject_key)``，``fingerprint`` 是输入事实的哈希：
    数据一变，指纹就变，旧解读自动失效 —— 避免页面展示基于过期数据的结论。
    """

    __tablename__ = "ai_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # space / reader / dashboard / acquisition
    scope = Column(String(30), nullable=False, index=True)
    # 读者画像用 user_id；空间/仪表盘用空串（全局唯一一条当前解读）
    subject_key = Column(String(60), nullable=False, default="")
    # 输入事实的 sha256，用于判断缓存是否过期
    fingerprint = Column(String(64), nullable=False, index=True)
    title = Column(String(300))
    summary = Column(Text)
    findings = Column(JSON)
    actions = Column(JSON)
    provider = Column(String(20))
    # 生成时实际引用到的数字，供前端逐项核对
    cited_numbers = Column(JSON)
    created_at = Column(DateTime, default=func.now())

    __table_args__ = (UniqueConstraint("scope", "subject_key", name="uq_ai_analysis_scope_subject"),)

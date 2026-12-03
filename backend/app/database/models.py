"""SQLAlchemy ORM 数据模型定义"""

import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, relationship

from app.utils.datetimes import now_local_naive


class Base(DeclarativeBase):
    """ORM 模型声明基类"""

    pass


# 用户账号


class User(Base):
    """用户账号、角色及读者基础资料"""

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
    # 令牌版本号（改密或重置密码后自增以使旧令牌失效）
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    # 资料可见范围（public / peers / private）
    profile_visibility = Column(
        String(20), nullable=False, default="peers", server_default="peers"
    )
    # 撮合结果中是否公开院系专业信息
    show_affiliation = Column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    created_at = Column(DateTime, default=now_local_naive)

    sessions = relationship("ChatSession", back_populates="user")
    borrowing_records = relationship("BorrowingRecord", back_populates="user")
    preference_tags = relationship("UserPreferenceTag", back_populates="user")
    recommendation_records = relationship("RecommendationRecord", back_populates="user")
    memory_entries = relationship("UserMemoryEntry", back_populates="user")
    memory_items = relationship("UserMemoryItem", back_populates="user")
    reading_preference = relationship(
        "UserReadingPreference", back_populates="user", uselist=False
    )
    community_memberships = relationship("CommunityMember", back_populates="user")


# 馆藏架位


class Location(Base):
    """馆藏楼层、区域与书架位置"""

    __tablename__ = "locations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    floor = Column(Integer, nullable=False)
    section = Column(String(50), nullable=False)
    shelf = Column(String(20), nullable=False)
    description = Column(String(200))

    books = relationship("Book", back_populates="location")


# 馆藏图书


class Book(Base):
    """馆藏书目实体"""

    __tablename__ = "books"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 书目控制号（导入幂等键与 OPAC 记录号映射）
    marc_no = Column(String(64), unique=True, index=True)
    # 索书号（排架检索号）
    call_no = Column(String(64), index=True)
    # 题名索引（支持书目查重分组聚合）
    title = Column(String(200), nullable=False, index=True)
    author = Column(String(100))
    isbn = Column(String(20), index=True)
    publisher = Column(String(100))
    category = Column(String(50), index=True)
    description = Column(Text)
    location_id = Column(Integer, ForeignKey("locations.id"), index=True)
    status = Column(String(20), default="available")

    __table_args__ = (
        CheckConstraint(
            status.in_(["available", "borrowed", "reserved"]),
            name="ck_book_status",
        ),
    )
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    location = relationship("Location", back_populates="books")
    borrowing_records = relationship("BorrowingRecord", back_populates="book")


# 规章制度


class Regulation(Base):
    """图书馆规章制度条目"""

    __tablename__ = "regulations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    effective_date = Column(Date)
    # 官网同步条目来源地址
    source_url = Column(String(1000))
    is_vectorized = Column(Boolean, default=False)
    created_at = Column(DateTime, default=now_local_naive)


# 知识库


class KnowledgeEntry(Base):
    """通用知识库检索条目"""

    __tablename__ = "knowledge_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    source = Column(String(20), nullable=False)
    source_url = Column(String(500))
    is_vectorized = Column(Boolean, default=False)
    status = Column(
        String(20), default="completed"
    )  # 处理状态（processing / completed / failed）
    vectorization_version = Column(Integer, default=0)  # 向量化版本（0 分块，1 单向量）
    created_at = Column(DateTime, default=now_local_naive)
    # 更新时间索引（支持列表倒序分页）
    updated_at = Column(
        DateTime, default=now_local_naive, onupdate=now_local_naive, index=True
    )


# 对话会话


class ChatSession(Base):
    """用户对话会话容器"""

    __tablename__ = "chat_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    title = Column(String(200))
    created_at = Column(DateTime, default=now_local_naive)
    # 更新时间索引（支持会话列表倒序分页）
    updated_at = Column(
        DateTime, default=now_local_naive, onupdate=now_local_naive, index=True
    )
    # 会话置顶标记
    pinned = Column(Boolean, nullable=False, default=False, server_default="0")

    user = relationship("User", back_populates="sessions")
    messages = relationship(
        "ChatMessage",
        back_populates="session",
        order_by="ChatMessage.created_at",
        cascade="all, delete-orphan",
    )


# 对话消息


class ChatMessage(Base):
    """会话消息记录及结构化扩展载荷"""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id"), index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    # 整理后的工具执行步骤摘要列表
    tool_steps = Column(JSON)
    # 思考与工具调用交错时间线
    process_steps = Column(JSON)
    # 结构化参考来源引用列表
    sources = Column(JSON)
    # 结构化书目与业务结果卡片列表
    cards = Column(JSON)
    # 服务端联网工具原始响应条目
    server_tool_items = Column(JSON)
    # 单附件文件名（兼容历史消息展示）
    attachment_name = Column(String(200))
    # 多附件摘要列表
    attachments = Column(JSON)
    # 深度思考正文与耗时（秒）
    reasoning = Column(Text)
    reasoning_seconds = Column(Integer)
    created_at = Column(DateTime, default=now_local_naive)

    session = relationship("ChatSession", back_populates="messages")
    attachment_rows = relationship(
        "ChatAttachment", back_populates="message", cascade="all, delete-orphan"
    )


class ChatAttachment(Base):
    """对话附件元数据及存储引用"""

    __tablename__ = "chat_attachments"

    id = Column(String(64), primary_key=True)
    # 归属主体标识（格式 user:<id>）
    owner = Column(String(128), nullable=False, index=True)
    session_id = Column(
        String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )
    message_id = Column(
        Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True
    )
    filename = Column(String(255), nullable=False)
    mime = Column(String(128), nullable=False)
    size = Column(Integer, nullable=False)
    # 附件类型（image / document / text）
    kind = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    sha256 = Column(String(64), nullable=False)
    text = Column(Text)
    # 远端 Files API 文件标识与过期时间
    file_id = Column(String(128))
    file_expires_at = Column(DateTime)
    created_at = Column(DateTime, default=now_local_naive)

    message = relationship("ChatMessage", back_populates="attachment_rows")


# 借阅流水


class BorrowingRecord(Base):
    """读者借阅与归还状态记录"""

    __tablename__ = "borrowing_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # 图书外键索引（支持闲置复本关联查询）
    book_id = Column(Integer, ForeignKey("books.id"), nullable=False, index=True)
    borrowed_at = Column(DateTime, default=now_local_naive)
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


# 读者偏好与热门书单


class UserPreferenceTag(Base):
    """带权重与来源标记的读者兴趣标签"""

    __tablename__ = "user_preference_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tag = Column(String(50), nullable=False)
    weight = Column(Integer, default=1)
    # 标签来源（chat / feedback / borrowing / explicit）
    source = Column(String(30), default="chat")
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    __table_args__ = (UniqueConstraint("user_id", "tag", name="uq_user_tag"),)

    user = relationship("User", back_populates="preference_tags")


class CatalogHighlight(Base):
    """OPAC 热门榜单与官网推荐书单快照"""

    __tablename__ = "catalog_highlights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(20), nullable=False, index=True)  # opac / library
    kind = Column(String(40), nullable=False, index=True)
    scope = Column(String(20), nullable=False, default="ALL")
    rank = Column(Integer, nullable=False)
    marc_no = Column(String(64), index=True)
    title = Column(String(500), nullable=False)
    author = Column(String(300))
    publisher = Column(String(300))
    call_no = Column(String(120))
    cover_url = Column(String(500))
    source_url = Column(String(500))
    metric_name = Column(String(50))
    metric_value = Column(String(80))
    summary = Column(Text)
    item_type = Column(
        String(20), nullable=False, default="book"
    )  # book / article / search
    published_at = Column(String(20))
    extra = Column(JSON, default=dict)
    synced_at = Column(DateTime, default=now_local_naive, nullable=False)

    __table_args__ = (
        Index("ix_catalog_highlights_group", "source", "kind", "scope", "rank"),
    )


class CatalogHighlightSync(Base):
    """热门榜单与书单分组同步状态记录"""

    __tablename__ = "catalog_highlight_syncs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(20), nullable=False)
    kind = Column(String(40), nullable=False)
    status = Column(String(20), nullable=False)  # success / error
    item_count = Column(Integer, default=0, nullable=False)
    error = Column(Text)
    synced_at = Column(DateTime, default=now_local_naive, nullable=False)

    __table_args__ = (
        UniqueConstraint("source", "kind", name="uq_catalog_highlight_sync"),
    )


# 推荐记录


class RecommendationRecord(Base):
    """图书推荐记录及用户采纳状态"""

    __tablename__ = "recommendation_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    query_context = Column(String(500))
    keywords_used = Column(JSON)
    recommended_books = Column(JSON)
    accepted = Column(Boolean, nullable=True)
    created_at = Column(DateTime, default=now_local_naive)

    user = relationship("User", back_populates="recommendation_records")


# 长期记忆


class UserMemoryEntry(Base):
    """LangGraph Store 持久化键值条目"""

    __tablename__ = "user_memory_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    namespace = Column(String(200), nullable=False)
    key = Column(String(200), nullable=False)
    value = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    __table_args__ = (
        UniqueConstraint("user_id", "namespace", "key", name="uq_user_memory_ns_key"),
    )

    user = relationship("User", back_populates="memory_entries")


class UserMemoryItem(Base):
    """读者显式维护的长期记忆条目"""

    __tablename__ = "user_memory_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # 记忆分类（fact / preference / goal / dislike）
    kind = Column(String(20), nullable=False, default="fact")
    title = Column(String(100), nullable=False)
    content = Column(Text, nullable=False, default="")
    tags = Column(JSON, nullable=False, default=list)
    pinned = Column(Boolean, nullable=False, default=False, server_default="0")
    # 启用标记（停用条目不注入对话上下文）
    active = Column(Boolean, nullable=False, default=True, server_default="1")
    source = Column(String(20), nullable=False, default="user")
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    user = relationship("User", back_populates="memory_items")


class UserReadingPreference(Base):
    """用户结构化阅读偏好配置"""

    __tablename__ = "user_reading_preferences"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True
    )
    favorite_categories = Column(JSON, nullable=False, default=list)
    favorite_authors = Column(JSON, nullable=False, default=list)
    formats = Column(JSON, nullable=False, default=list)
    languages = Column(JSON, nullable=False, default=list)
    notes = Column(Text, nullable=False, default="")
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    user = relationship("User", back_populates="reading_preference")


# 特藏数字人文


class SpecialCollectionItem(Base):
    """特藏资源元数据及正文内容"""

    __tablename__ = "special_collection_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    # 特藏类型（minnan / hongshu / language / other）
    collection_type = Column(String(30), nullable=False, default="other", index=True)
    creator = Column(String(120))
    era = Column(String(60))
    language = Column(String(40), default="zh")
    # 载体形态（古籍 / 手稿 / 拓片 / 照片 / 口述史 / 期刊等）
    carrier = Column(String(40))
    description = Column(Text)
    content = Column(Text)
    # 来源地址（libdata:/demo: 前缀受部分唯一索引约束）
    source_url = Column(String(500))
    keywords = Column(JSON)
    is_vectorized = Column(Boolean, default=False)
    # 条目状态（completed / archived）
    status = Column(String(20), default="completed")
    # 归档前正文快照
    content_archive = Column(Text)
    archived_at = Column(DateTime)
    archive_reason = Column(String(200))
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    __table_args__ = (
        Index(
            "ix_special_collection_items_source_url",
            "source_url",
            unique=True,
            sqlite_where=text(
                "source_url LIKE 'libdata:scholar:%' OR source_url LIKE 'demo:%'"
            ),
        ),
    )

    triples = relationship(
        "KnowledgeTriple", back_populates="item", cascade="all, delete-orphan"
    )
    exhibition_stops = relationship("ExhibitionStop", back_populates="item")


class KnowledgeTriple(Base):
    """特藏知识图谱三元组实体关系"""

    __tablename__ = "knowledge_triples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(
        Integer,
        ForeignKey("special_collection_items.id", ondelete="CASCADE"),
        index=True,
    )
    subject = Column(String(200), nullable=False, index=True)
    # 关系谓词索引（支持图谱 SQL 谓词下推筛选）
    predicate = Column(String(80), nullable=False, index=True)
    object = Column(String(200), nullable=False, index=True)
    # 实体类型（person / place / org / work / event / time / concept）
    subject_type = Column(String(30), default="concept")
    object_type = Column(String(30), default="concept")
    confidence = Column(String(10), default="medium")
    # 三元组原文依据片段
    source_span = Column(Text)
    created_at = Column(DateTime, default=now_local_naive)

    item = relationship("SpecialCollectionItem", back_populates="triples")


class KnowledgeEntityAlias(Base):
    """图谱实体人工别名映射表"""

    __tablename__ = "knowledge_entity_aliases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    alias = Column(String(200), nullable=False, unique=True, index=True)
    canonical = Column(String(200), nullable=False, index=True)
    kind = Column(String(30))
    note = Column(String(200))
    created_at = Column(DateTime, default=now_local_naive)


class Exhibition(Base):
    """虚拟策展及展线大纲"""

    __tablename__ = "exhibitions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    # 展览首屏副标题与展期
    subtitle = Column(String(300))
    period = Column(String(100))
    curator = Column(String(100))
    theme = Column(String(200))
    # 策展意图说明文本
    description = Column(Text)
    narrative = Column(Text)
    # 展项站点列表（item_id / title / caption / order / section_index）
    stops = Column(JSON)
    # 策展章节、标签、关联节点与版式配置
    sections = Column(JSON)
    tags = Column(JSON)
    graph_nodes = Column(JSON)
    layout = Column(JSON)
    # 人工整理外部参考来源列表
    sources = Column(JSON)
    # 展览发布状态（draft / published / archived）
    status = Column(String(20), default="draft", index=True)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    stop_rows = relationship(
        "ExhibitionStop", back_populates="exhibition", cascade="all, delete-orphan"
    )


class ExhibitionStop(Base):
    """虚拟展览展线站点"""

    __tablename__ = "exhibition_stops"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exhibition_id = Column(
        Integer,
        ForeignKey("exhibitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_id = Column(
        Integer, ForeignKey("special_collection_items.id", ondelete="SET NULL")
    )
    order_index = Column(Integer, default=0)
    # 所属章节下标（对应 Exhibition.sections 索引）
    section_index = Column(Integer, default=0)
    title = Column(String(200))
    caption = Column(Text)

    exhibition = relationship("Exhibition", back_populates="stop_rows")
    item = relationship("SpecialCollectionItem", back_populates="exhibition_stops")


# 阅读推广与学习社群


class ReadingPromotion(Base):
    """AIGC 阅读推广文案记录"""

    __tablename__ = "reading_promotions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 推广文体类型（review / recommendation / activity）
    kind = Column(String(20), nullable=False, index=True)
    book_title = Column(String(200))
    title = Column(String(300))
    content = Column(Text, nullable=False)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)


class CommunityGroup(Base):
    """兴趣图谱聚类生成的学习社群"""

    __tablename__ = "community_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    theme = Column(String(200))
    keywords = Column(JSON)
    member_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    members = relationship(
        "CommunityMember", back_populates="group", cascade="all, delete-orphan"
    )


class CommunityMember(Base):
    """学习社群成员关联及亲和度"""

    __tablename__ = "community_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(
        Integer,
        ForeignKey("community_groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 用户兴趣向量与社群质心余弦相似度
    affinity = Column(String(10))
    created_at = Column(DateTime, default=now_local_naive)

    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_community_member"),
    )

    group = relationship("CommunityGroup", back_populates="members")
    user = relationship("User", back_populates="community_memberships")


class CollectionInsight(Base):
    """馆藏采购、闲置与查重分析洞察"""

    __tablename__ = "collection_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 洞察类型（purchase / idle / duplicate / category_gap / borrowed_hot）
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=now_local_naive)


# 空间使用分析表


class SeatReservation(Base):
    """座位预约流水记录"""

    __tablename__ = "seat_reservations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 匿名化读者统计标识
    student_id = Column(String(40), index=True)
    floor = Column(String(10), index=True)
    area = Column(String(20), index=True)  # 区域方位（北 / 南 / 东 / 西）
    seat_no = Column(String(20))  # 座位编号
    reserve_date = Column(Date, index=True)
    time_slot = Column(String(20), index=True)  # 预约时段
    # 预约履约状态（签退 / 超时签退 / 释放）
    status = Column(String(20), index=True)
    reserved_at = Column(DateTime)
    # 签到与签退时间戳
    checkin_out_at = Column(DateTime)
    created_at = Column(DateTime, default=now_local_naive)


class StudyRoomReservation(Base):
    """研讨室预约流水记录"""

    __tablename__ = "study_room_reservations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    term = Column(String(20), index=True)  # 学期代码
    account = Column(String(40), index=True)  # 匿名化预约账号
    members = Column(Text)  # 逗号分隔组员标识
    member_count = Column(Integer, default=1)  # 参与总人数
    room = Column(String(60), index=True)  # 研讨室房间名
    time_slot = Column(String(30))  # 预约时段
    reserve_date = Column(Date, index=True)
    created_at = Column(DateTime, default=now_local_naive)


class GateAccess(Base):
    """门禁刷卡时间明细记录"""

    __tablename__ = "gate_accesses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)  # 匿名化读者标识
    gender = Column(String(4))
    accessed_at = Column(DateTime, index=True)
    gate = Column(String(20), index=True)  # 通道编号
    department = Column(String(80), index=True)
    created_at = Column(DateTime, default=now_local_naive)


class GateVisitCount(Base):
    """门禁入馆累计人次汇总"""

    __tablename__ = "gate_visit_counts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)
    department = Column(String(80), index=True)
    visit_count = Column(Integer, default=0, index=True)
    created_at = Column(DateTime, default=now_local_naive)


class SpaceInsight(Base):
    """空间利用分布分析洞察"""

    __tablename__ = "space_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 洞察类型（peak_hours / area_imbalance / slot_demand / timeout_rate / room_utilization / gate_flow / exam_prep）
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=now_local_naive)


class ExamPrepRegistration(Base):
    """备考联盟登记记录"""

    __tablename__ = "exam_prep_registrations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 匿名化读者统计标识
    student_id = Column(String(40), index=True)
    # 备考方向（考研 / 考公务员 / 司法考试 / 考雅思托福）
    prep_type = Column(String(30), index=True)
    grade = Column(String(20), index=True)
    enroll_year = Column(String(10))
    graduate_year = Column(String(10))
    gender = Column(String(4))
    registered_at = Column(DateTime, index=True)
    # 学期代码补充字段
    term_code = Column(String(20), index=True)
    created_at = Column(DateTime, default=now_local_naive)


class Activity(Base):
    """图书馆排期活动实体"""

    __tablename__ = "activities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(300), nullable=False)
    # 列表页一句话摘要
    summary = Column(String(500))
    content = Column(Text)

    # 活动起止时间与全天标记
    start_at = Column(DateTime, index=True)
    end_at = Column(DateTime)
    all_day = Column(Boolean, default=False)

    location = Column(String(200))
    organizer = Column(String(200))
    # 活动类型（讲座 / 展览 / 读书会 / 培训 / 竞赛 / 其他）
    kind = Column(String(30), default="其他", index=True)
    registration_url = Column(String(500))
    cover_image_url = Column(String(500))

    # 数据来源（manual / wechat_import / wechat_sync）
    source = Column(String(20), default="manual", nullable=False, index=True)
    source_url = Column(String(500))
    # 发布状态（published / draft / cancelled）
    status = Column(String(20), default="published", nullable=False, index=True)

    # AI 整理过程与溯源校验字段
    content_raw = Column(Text)  # 原始抓取文本快照
    refine_status = Column(
        String(20), default="pending", index=True
    )  # 整理状态（pending / running / done / failed / skipped）
    refined_at = Column(DateTime)
    refine_provider = Column(String(20))
    refine_notes = Column(Text)  # 模型自报存疑说明
    field_evidence = Column(JSON)  # 字段原文依据映射
    field_verified = Column(JSON)  # 字段回填校验结果
    field_confidence = Column(JSON)  # 字段抽取置信度

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class LatestNews(Base):
    """官网最新消息、通知公告与学术讲座条目"""

    __tablename__ = "latest_news"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(
        String(20), nullable=False, index=True
    )  # 栏目分类（latest / notice / lecture）
    title = Column(String(500), nullable=False)
    summary = Column(Text)
    content = Column(Text)
    # 官网正文结构化 HTML
    content_html = Column(Text)
    source_url = Column(String(1000), nullable=False, unique=True)
    published_at = Column(DateTime, index=True)
    status = Column(String(20), default="pending", nullable=False, index=True)
    review_reason = Column(Text)
    reviewed_at = Column(DateTime)
    last_seen_at = Column(DateTime, index=True)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class LatestNewsSyncRun(Base):
    """官网最新消息同步任务执行记录"""

    __tablename__ = "latest_news_sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trigger = Column(String(20), nullable=False)  # 触发方式（scheduled / manual）
    status = Column(String(20), nullable=False, default="running")
    started_at = Column(DateTime, nullable=False, default=now_local_naive)
    finished_at = Column(DateTime)
    fetched = Column(Integer, default=0)
    added = Column(Integer, default=0)
    published = Column(Integer, default=0)
    rejected = Column(Integer, default=0)
    pending = Column(Integer, default=0)
    error = Column(Text)


class SyncSetting(Base):
    """同步任务管理端持久化配置"""

    __tablename__ = "sync_settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task = Column(String(40), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=True)
    interval_hours = Column(Float, nullable=False)
    months = Column(Integer)
    updated_by = Column(String(100))
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class SyncRun(Base):
    """通用同步任务运行记录"""

    __tablename__ = "sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task = Column(String(40), nullable=False, index=True)
    trigger = Column(
        String(20), nullable=False, default="manual"
    )  # 触发方式（scheduled / manual）
    status = Column(String(20), nullable=False, default="running", index=True)
    started_at = Column(DateTime, nullable=False, default=now_local_naive, index=True)
    finished_at = Column(DateTime)
    summary = Column(JSON, default=dict)
    error = Column(Text)

    __table_args__ = (Index("ix_sync_runs_task_started", "task", "started_at"),)


class ReadingArticle(Base):
    """官网阅读活动专题档案条目"""

    __tablename__ = "reading_articles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_key = Column(String(80), nullable=False, index=True)
    project_label = Column(String(100), nullable=False)
    title = Column(String(500), nullable=False)
    summary = Column(Text)
    published_at = Column(Date, index=True)
    source_url = Column(String(1000), nullable=False, unique=True)
    # 站外链接标记（不抓取外链正文）
    is_external = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class AiAnalysis(Base):
    """AI 解读层结果缓存（按 scope 与 subject_key 唯一）"""

    __tablename__ = "ai_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 解读作用域（space / reader / dashboard / acquisition）
    scope = Column(String(30), nullable=False, index=True)
    # 解读对象标识（读者画像存 user_id，全局解读为空串）
    subject_key = Column(String(60), nullable=False, default="")
    # 输入事实摘要 SHA-256 指纹
    fingerprint = Column(String(64), nullable=False, index=True)
    title = Column(String(300))
    summary = Column(Text)
    findings = Column(JSON)
    actions = Column(JSON)
    provider = Column(String(20))
    # 解读正文引用的原始指标数值清单
    cited_numbers = Column(JSON)
    created_at = Column(DateTime, default=now_local_naive)

    __table_args__ = (
        UniqueConstraint("scope", "subject_key", name="uq_ai_analysis_scope_subject"),
    )

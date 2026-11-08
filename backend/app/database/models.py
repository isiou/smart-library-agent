"""SQLAlchemy ORM 模型：业务数据、特藏数字人文、空间、活动与 AI 解读的全部表定义。"""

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
    """全部 ORM 模型的声明基类。"""

    pass


# 用户


class User(Base):
    """账号、角色与读者基础信息。"""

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
    # 改密/管理员重置时自增，旧 JWT 立即失效；普通登出不改服务端状态。
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    # 资料可见性：public（登录用户可见）/ peers（仅撮合结果）/ private（仅自己与管理员）。
    profile_visibility = Column(String(20), nullable=False, default="peers", server_default="peers")
    # 是否在撮合结果中展示院系/专业；默认隐藏。
    show_affiliation = Column(Boolean, nullable=False, default=False, server_default="0")
    created_at = Column(DateTime, default=now_local_naive)

    sessions = relationship("ChatSession", back_populates="user")
    borrowing_records = relationship("BorrowingRecord", back_populates="user")
    preference_tags = relationship("UserPreferenceTag", back_populates="user")
    recommendation_records = relationship("RecommendationRecord", back_populates="user")
    memory_entries = relationship("UserMemoryEntry", back_populates="user")
    memory_items = relationship("UserMemoryItem", back_populates="user")
    reading_preference = relationship("UserReadingPreference", back_populates="user", uselist=False)
    community_memberships = relationship("CommunityMember", back_populates="user")


# 藏书位置


class Location(Base):
    """图书所在的楼层、区域与书架。"""

    __tablename__ = "locations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    floor = Column(Integer, nullable=False)
    section = Column(String(50), nullable=False)
    shelf = Column(String(20), nullable=False)
    description = Column(String(200))

    books = relationship("Book", back_populates="location")


# 图书


class Book(Base):
    """馆藏书目记录。"""

    __tablename__ = "books"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 图书馆系统的书目记录号（开放数据中的 ID 列）。
    # 既是 online 模式下 marc_no 的本地对应物，也是导入时的幂等键。
    marc_no = Column(String(64), unique=True, index=True)
    # 索书号（排架号），如 I247.55/286。馆员与读者实际用来找书的就是它。
    call_no = Column(String(64), index=True)
    # 书名必须建索引：馆藏分析按书名 `GROUP BY ... HAVING count(*) > 1` 找编目重复，
    # 并且对每个候选书名做一次「同名的还有几册」的关联计数。45 万册上这两种查询
    # 没有索引就是全表扫描。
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
    """图书馆规章制度条目。"""

    __tablename__ = "regulations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    effective_date = Column(Date)
    # 官网导入的规则保留原链接；手工录入的历史行为空。
    source_url = Column(String(1000))
    is_vectorized = Column(Boolean, default=False)
    created_at = Column(DateTime, default=now_local_naive)


# 知识库条目


class KnowledgeEntry(Base):
    """通用知识库的一条可检索文本。"""

    __tablename__ = "knowledge_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), index=True)
    source = Column(String(20), nullable=False)
    source_url = Column(String(500))
    is_vectorized = Column(Boolean, default=False)
    status = Column(String(20), default="completed")  # 取值：processing / completed / failed
    vectorization_version = Column(Integer, default=0)  # 0=旧格式(chunk), 1=新格式(单向量)
    created_at = Column(DateTime, default=now_local_naive)
    # 知识库列表每次请求都按 updated_at 倒序分页（knowledge.py 列表），
    # 无索引时每条列表请求都是一次全表排序，所以这列必须是索引列。
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive, index=True)


# 对话会话


class ChatSession(Base):
    """一次对话的容器，按用户归属。"""

    __tablename__ = "chat_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    title = Column(String(200))
    created_at = Column(DateTime, default=now_local_naive)
    # 会话列表每次请求都按 updated_at 倒序（chat.py 会话列表），必须走索引而不是
    # 每次请求都全表排序。
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive, index=True)
    # 置顶会话排在列表最前；重命名/置顶不应改写 updated_at（否则会话会被错误
    # 归入「今天」），路由里用显式自赋值压住 onupdate。
    pinned = Column(Boolean, nullable=False, default=False, server_default="0")

    user = relationship("User", back_populates="sessions")
    messages = relationship(
        "ChatMessage",
        back_populates="session",
        order_by="ChatMessage.created_at",
        cascade="all, delete-orphan",
    )


# 聊天消息


class ChatMessage(Base):
    """会话中的一条消息（含思考过程、工具步骤与参考来源）。"""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id"), index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    # 结构化工具步骤：[{tool, status, summary}]，summary 是服务端算好的一行结果。
    # 不存原始返回——那是给模型的检索上下文，含 `[参考 N] (相关度)` 之类内部标记。
    tool_steps = Column(JSON)
    # 思考与工具按发生顺序的完整时间线：
    # [{type:"reasoning", text}, {type:"tool", call:{tool,status,summary}}]。
    # 只存 tool_steps 会丢失“思考—工具—再思考”的交错位置，刷新后工具会全排到末尾。
    process_steps = Column(JSON)
    # 结构化 RAG 引用：[{index, title, score, entry_id, source, category}]
    sources = Column(JSON)
    # 结构化结果卡片：[{kind, mode, items}]。书目与馆藏位置由工具读取数据库/OPAC 后
    # 发布，模型不参与填写；刷新后据此重建卡片与内嵌反馈。
    cards = Column(JSON)
    # 这条用户消息携带的附件名。只存名字：附件正文是「随这一次提问注入」的，
    # 会话历史里回放整篇正文既浪费又可能早已过期（进程内暂存有 TTL）。
    attachment_name = Column(String(200))
    # 多附件摘要：[{id,name,mime,size,kind}]。attachment_name 保留给旧消息回放。
    attachments = Column(JSON)
    # 助手消息的思考内容与耗时（「已思考（用时 N 秒）」）。开着「深度思考」才有。
    reasoning = Column(Text)
    reasoning_seconds = Column(Integer)
    created_at = Column(DateTime, default=now_local_naive)

    session = relationship("ChatSession", back_populates="messages")
    attachment_rows = relationship("ChatAttachment", back_populates="message", cascade="all, delete-orphan")


class ChatAttachment(Base):
    """上传附件的元数据；原文件在本地存储，后续可替换成 OSS 实现。"""

    __tablename__ = "chat_attachments"

    id = Column(String(64), primary_key=True)
    # owner 形如 user:<id>；游客附件只走进程内存，不写这张表。
    owner = Column(String(128), nullable=False, index=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    message_id = Column(Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True)
    filename = Column(String(255), nullable=False)
    mime = Column(String(128), nullable=False)
    size = Column(Integer, nullable=False)
    # image / document / text：图片走模型原生内容块，文档走抽取文本。
    kind = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    sha256 = Column(String(64), nullable=False)
    text = Column(Text)
    created_at = Column(DateTime, default=now_local_naive)

    message = relationship("ChatMessage", back_populates="attachment_rows")


# 借阅记录


class BorrowingRecord(Base):
    """一条借阅流水，含归还与逾期状态。"""

    __tablename__ = "borrowing_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # `book_id` 必须有索引：`collection_insight_service._idle_counts` 要在 45 万册
    # 馆藏上做 `NOT EXISTS(... WHERE borrowing_records.book_id = books.id)`，缺索引时
    # 退化成 45 万次 correlated 全表扫描。实测单条查询 38.9 秒（两条合计 76 秒），
    # 有索引后 0.09 秒。存量库由 `session._run_migrations` 的
    # `CREATE INDEX IF NOT EXISTS` 补上。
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


# 用户偏好标签


class UserPreferenceTag(Base):
    """带权重与来源标记的读者偏好标签。"""

    __tablename__ = "user_preference_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tag = Column(String(50), nullable=False)
    weight = Column(Integer, default=1)
    # 来源标记，无约束，取值与写入方一一对应：
    #   - `chat` —— 对话记忆工具（`app/tools/memory_tools.py`）
    #   - `feedback` —— 推荐反馈（`POST /memory/recommendation/feedback`）
    #   - `borrowing` —— 由借阅记录派生（`POST /memory/rebuild`，及演示数据播种）
    #   - `explicit` —— 演示数据里人工指定的偏好（`scripts/seed_demo.py`）
    source = Column(String(30), default="chat")
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    __table_args__ = (UniqueConstraint("user_id", "tag", name="uq_user_tag"),)

    user = relationship("User", back_populates="preference_tags")


# 热门与馆员推荐快照


class CatalogHighlight(Base):
    """OPAC 热门榜与图书馆官网书单的当前快照。

    每个 `(source, kind)` 是一次同步的整体，重同步时替换该组行；抓取失败时保留
    上一份快照，避免外部站点短暂不可用就把页面清空。
    """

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
    item_type = Column(String(20), nullable=False, default="book")  # book / article / search
    published_at = Column(String(20))
    extra = Column(JSON, default=dict)
    synced_at = Column(DateTime, default=now_local_naive, nullable=False)

    __table_args__ = (Index("ix_catalog_highlights_group", "source", "kind", "scope", "rank"),)


class CatalogHighlightSync(Base):
    """每个热门/推荐组最近一次同步的结果。"""

    __tablename__ = "catalog_highlight_syncs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(20), nullable=False)
    kind = Column(String(40), nullable=False)
    status = Column(String(20), nullable=False)  # success / error
    item_count = Column(Integer, default=0, nullable=False)
    error = Column(Text)
    synced_at = Column(DateTime, default=now_local_naive, nullable=False)

    __table_args__ = (UniqueConstraint("source", "kind", name="uq_catalog_highlight_sync"),)


# 推荐记录


class RecommendationRecord(Base):
    """一次推荐产出的书目与采纳情况。"""

    __tablename__ = "recommendation_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    query_context = Column(String(500))
    keywords_used = Column(JSON)
    recommended_books = Column(JSON)
    accepted = Column(Boolean, nullable=True)
    created_at = Column(DateTime, default=now_local_naive)

    user = relationship("User", back_populates="recommendation_records")


# 长期记忆条目


class UserMemoryEntry(Base):
    """LangGraph Store 后端的记忆条目。"""

    __tablename__ = "user_memory_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    namespace = Column(String(200), nullable=False)
    key = Column(String(200), nullable=False)
    value = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    __table_args__ = (UniqueConstraint("user_id", "namespace", "key", name="uq_user_memory_ns_key"),)

    user = relationship("User", back_populates="memory_entries")


class UserMemoryItem(Base):
    """读者自己维护的长期记忆条目（区别于模型自动积累的偏好标签）。"""

    __tablename__ = "user_memory_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # fact / preference / goal / dislike；前端按此分组展示。
    kind = Column(String(20), nullable=False, default="fact")
    title = Column(String(100), nullable=False)
    content = Column(Text, nullable=False, default="")
    tags = Column(JSON, nullable=False, default=list)
    pinned = Column(Boolean, nullable=False, default=False, server_default="0")
    # 停用后仍保留在面板里，但不参与对话上下文注入。
    active = Column(Boolean, nullable=False, default=True, server_default="1")
    source = Column(String(20), nullable=False, default="user")
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    user = relationship("User", back_populates="memory_items")


class UserReadingPreference(Base):
    """用户显式维护的阅读偏好；每个用户至多一行。"""

    __tablename__ = "user_reading_preferences"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    favorite_categories = Column(JSON, nullable=False, default=list)
    favorite_authors = Column(JSON, nullable=False, default=list)
    formats = Column(JSON, nullable=False, default=list)
    languages = Column(JSON, nullable=False, default=list)
    notes = Column(Text, nullable=False, default="")
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    user = relationship("User", back_populates="reading_preference")


# 特藏数字人文（闽南地方文献 / 红树学人档案 / 语言文化资料）


class SpecialCollectionItem(Base):
    """特藏的一条资源。

    刻意不复用 `KnowledgeEntry`：特藏带创作者 / 年代 / 语种 / 载体等来源信息，
    通用知识库不建模这些字段，而知识图谱与虚拟策展要靠它们。
    """

    __tablename__ = "special_collection_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    # 取值：minnan(闽南地方文献) / hongshu(红树学人档案) / language(语言文化) / other
    collection_type = Column(String(30), nullable=False, default="other", index=True)
    creator = Column(String(120))
    era = Column(String(60))
    language = Column(String(40), default="zh")
    # 载体形态：古籍 / 手稿 / 拓片 / 照片 / 口述史 / 期刊 …
    carrier = Column(String(40))
    description = Column(Text)
    content = Column(Text)
    # 导入幂等键只在带标记的行上唯一：`libdata:scholar:<规范化姓名>` 与 `demo:…`。
    # 这两个前缀由导入脚本生成，重复导入会造出两份学者档案，而图谱里同一个名字会裂成
    # 两个节点。管理端手工录入的来源链接不在此列 —— 同一天然页可能对应多个条目，
    # 全局唯一会把合法的管理操作变成 IntegrityError。
    source_url = Column(String(500))
    keywords = Column(JSON)
    is_vectorized = Column(Boolean, default=False)
    # completed（正常）/ archived（清理后归档，公开展示与检索均隐藏）
    status = Column(String(20), default="completed")
    # 归档前的正文快照。清理脚本按主题裁剪论文时，原文不能被丢弃 ——
    # 回滚、复核与「为什么删掉了这一行」都只能靠它。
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
            sqlite_where=text("source_url LIKE 'libdata:scholar:%' OR source_url LIKE 'demo:%'"),
        ),
    )

    triples = relationship("KnowledgeTriple", back_populates="item", cascade="all, delete-orphan")
    exhibition_stops = relationship("ExhibitionStop", back_populates="item")


class KnowledgeTriple(Base):
    """从特藏正文抽取出的一个 (主语, 谓语, 宾语) 事实。

    关系化存储而不是上图谱数据库：语料规模小，SQLite 已经是本项目唯一的库，
    而前端画图只需要一份邻接表。
    """

    __tablename__ = "knowledge_triples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(
        Integer,
        ForeignKey("special_collection_items.id", ondelete="CASCADE"),
        index=True,
    )
    subject = Column(String(200), nullable=False, index=True)
    # 谓词是图谱筛选下推到 SQL 的主要过滤列（`special_collection_service` 按它取子图），
    # 40 万行上没有索引就是全表扫描。
    predicate = Column(String(80), nullable=False, index=True)
    object = Column(String(200), nullable=False, index=True)
    # 取值：person / place / org / work / event / time / concept
    subject_type = Column(String(30), default="concept")
    object_type = Column(String(30), default="concept")
    confidence = Column(String(10), default="medium")
    # 原文依据，用于溯源：图谱上的每条边都要能回指到出处的那段文字。
    # 同一列在两个端点里叫两个名字：`GET /graph` 的边上叫 `evidence`，
    # `GET /{id}/triples` 里叫 `source_span`。新增消费方两个都要认。
    source_span = Column(Text)
    created_at = Column(DateTime, default=now_local_naive)

    item = relationship("SpecialCollectionItem", back_populates="triples")


class KnowledgeEntityAlias(Base):
    """实体别名 → 规范名。

    三元组只存字符串，没有实体表；同一实体在不同资料里可能写作简繁两体、
    带或不带「先生/教授」，或使用约定俗成的简称。图谱展示前统一映射到规范名，
    否则同名实体会裂成多个节点、跨资料关系断裂。

    自动归一化（简繁、空白、敬称）在 `app/services/graph_alignment.py` 里完成；
    本表只保存无法由规则推导的人工别名。
    """

    __tablename__ = "knowledge_entity_aliases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    alias = Column(String(200), nullable=False, unique=True, index=True)
    canonical = Column(String(200), nullable=False, index=True)
    kind = Column(String(30))
    note = Column(String(200))
    created_at = Column(DateTime, default=now_local_naive)


class Exhibition(Base):
    """AI 辅助生成的虚拟策展（展线大纲）。"""

    __tablename__ = "exhibitions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    # 展览副标题与时间范围：独立展览页的首屏信息，不从 narrative 里截取。
    subtitle = Column(String(300))
    period = Column(String(100))
    curator = Column(String(100))
    theme = Column(String(200))
    # 策展人输入的语义化描述。与 theme 一起交给模型，单靠一个主题词
    # 无法表达「从海洋贸易讲到华侨网络」这类真实意图。
    description = Column(Text)
    narrative = Column(Text)
    # 结构：[{item_id, title, caption, order, section_index}]
    stops = Column(JSON)
    # 章节 / 标签 / 关联图谱节点 / 版式建议。都是模型输出，展示前已做校验。
    sections = Column(JSON)
    tags = Column(JSON)
    graph_nodes = Column(JSON)
    layout = Column(JSON)
    # 外部来源：[{label, url, kind}]。人工整理，不由模型生成 URL。
    sources = Column(JSON)
    # draft / published / archived。AI 生成先入草稿，管理员审核后再发布。
    status = Column(String(20), default="draft", index=True)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    stop_rows = relationship("ExhibitionStop", back_populates="exhibition", cascade="all, delete-orphan")


class ExhibitionStop(Base):
    """展线大纲上的一个站点。"""

    __tablename__ = "exhibition_stops"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exhibition_id = Column(
        Integer,
        ForeignKey("exhibitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_id = Column(Integer, ForeignKey("special_collection_items.id", ondelete="SET NULL"))
    order_index = Column(Integer, default=0)
    # 所属章节序号，对应 Exhibition.sections 的下标。
    section_index = Column(Integer, default=0)
    title = Column(String(200))
    caption = Column(Text)

    exhibition = relationship("Exhibition", back_populates="stop_rows")
    item = relationship("SpecialCollectionItem", back_populates="exhibition_stops")


# 阅读推广与学习社群


class ReadingPromotion(Base):
    """AIGC 阅读推广产出（书评 / 荐书文案 / 活动策划）。"""

    __tablename__ = "reading_promotions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 取值：review / recommendation / activity
    kind = Column(String(20), nullable=False, index=True)
    book_title = Column(String(200))
    title = Column(String(300))
    content = Column(Text, nullable=False)
    provider = Column(String(20))
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)


class CommunityGroup(Base):
    """学习社群：由兴趣图谱聚类得到。"""

    __tablename__ = "community_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    theme = Column(String(200))
    keywords = Column(JSON)
    member_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)

    members = relationship("CommunityMember", back_populates="group", cascade="all, delete-orphan")


class CommunityMember(Base):
    """用户对某个社群的兴趣度。"""

    __tablename__ = "community_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(
        Integer,
        ForeignKey("community_groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # 兴趣向量与社群质心的余弦相似度（0..1），存成 3 位小数的字符串（前端按百分比展示）。
    # 没有嵌入向量时不是余弦值，而是按词项数的退化估计 `1/len(terms)`，
    # 见 `interest_graph_service`。
    affinity = Column(String(10))
    created_at = Column(DateTime, default=now_local_naive)

    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_community_member"),)

    group = relationship("CommunityGroup", back_populates="members")
    user = relationship("User", back_populates="community_memberships")


class CollectionInsight(Base):
    """馆藏分析产出的一条洞察（采购建议 / 闲置复本 / 编目重复）。"""

    __tablename__ = "collection_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 取值按写入方分两组：purchase / idle / duplicate 归馆藏分析
    # （`collection_insight_service.OWNED_KINDS`，重算时只替换这三类）；
    # category_gap / borrowed_hot 归开放数据导入（`lib_book_service`）所有。
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=now_local_naive)


# 空间使用分析的数据表
#
# 这些表来自图书馆开放数据的空间类数据集。与读者行为数据不同，空间数据是
# 分布级的：关心「哪个区域 / 哪个时段 / 哪个院系」，而不是「某个人」。
# 开放数据里的读者标识是匿名化占位值（56,817 行只有 5,183 个唯一 ID，
# 78.1% 对应多个院系），所以任何按个人的结论都不可信；聚合到楼层 / 区域 /
# 时段 / 院系之后，结论才是可靠的。
#
# 因此这些表里的 `student_id` / `reader_id` 只用于去重与计数，绝不能被当作
# 真实身份，也不应据此产出面向个人的服务推荐。


class SeatReservation(Base):
    """座位预约记录（图书馆座位系统）。

    数据源 `seat_reservations`：49,466 行，GBK 编码。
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
    created_at = Column(DateTime, default=now_local_naive)


class StudyRoomReservation(Base):
    """研讨室预约记录。

    数据源 `study_rooms`：工作表「签到记录」，17,429 条。
    导入注意：首行是合并单元格伪表头（值「预约记录」），真实表头在其下一行。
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
    created_at = Column(DateTime, default=now_local_naive)


class GateAccess(Base):
    """门禁刷卡明细（每次刷卡一行）。

    数据源 `gate_accesses`：源文件 168,068 行，导入 165,656 行。
    这是唯一带真实时间戳的空间数据集（精确到毫秒），人流分析全部基于它。
    """

    __tablename__ = "gate_accesses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)  # 匿名化占位标识
    gender = Column(String(4))
    accessed_at = Column(DateTime, index=True)
    gate = Column(String(20), index=True)  # 1号通道 … 4号通道
    department = Column(String(80), index=True)
    created_at = Column(DateTime, default=now_local_naive)


class GateVisitCount(Base):
    """门禁入馆人次（每人一条累计值）。

    数据源 `gate_visits`：源文件 56,817 名读者，导入 40,000 行（其余行在源文件里是空的）。
    与 `GateAccess` 的区别：这是累计到馆次数的汇总表，没有时间维度，
    因此只能用来识别重度使用者与院系分布，不能做时段分析。
    """

    __tablename__ = "gate_visit_counts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reader_id = Column(String(40), index=True)
    department = Column(String(80), index=True)
    visit_count = Column(Integer, default=0, index=True)
    created_at = Column(DateTime, default=now_local_naive)


class SpaceInsight(Base):
    """空间使用分析产出的洞察（与 `CollectionInsight` 并列，面向空间改造决策）。

    由 `space_service.analyze_space_usage()` 聚合产出，全部是分布级结论。
    """

    __tablename__ = "space_insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 取值：peak_hours / area_imbalance / slot_demand / timeout_rate /
    # room_utilization / gate_flow / exam_prep（写入方均为 `space_service`）
    kind = Column(String(30), nullable=False, index=True)
    severity = Column(String(10), default="info")
    title = Column(String(300), nullable=False)
    detail = Column(Text)
    evidence = Column(JSON)
    created_at = Column(DateTime, default=now_local_naive)


class ExamPrepRegistration(Base):
    """备考联盟登记记录（考研 / 考公 / 司法 / 雅思托福）。

    数据源 `exam_prep`：工作表「预约登记」，17,670 条，覆盖 9,893 名学生，
    时间跨度 2011-09 到 2024-09。

    只导「预约登记」这一张表。另一张 Sheet1 是它的严格子集（交集 7,649，
    即 Sheet1 的全部学号都在预约登记里），只是多了「学期代码」列；
    两张都导会让总数重复计数。学期代码用来给已有记录补字段。

    与座位预约的区别：座位预约是 3 小时时段制的日常占座，备考联盟是按学期登记的
    长期备考座位。后者暴露出时段制的一个缺口——备考学生要的是能长期固定的位置，
    而不是每 3 小时抢一次。
    """

    __tablename__ = "exam_prep_registrations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 匿名化占位标识，仅用于去重与统计。
    student_id = Column(String(40), index=True)
    # 考研 / 考公务员 / 司法考试 / 考雅思托福
    prep_type = Column(String(30), index=True)
    grade = Column(String(20), index=True)
    enroll_year = Column(String(10))
    graduate_year = Column(String(10))
    gender = Column(String(4))
    registered_at = Column(DateTime, index=True)
    # 来自 Sheet1 的补充字段，可能为空。
    term_code = Column(String(20), index=True)
    created_at = Column(DateTime, default=now_local_naive)


class Activity(Base):
    """图书馆活动（讲座 / 展览 / 读书会 / 培训 / 竞赛）。

    独立成表而不是复用 `knowledge_entries` 加一个分类：活动有两个决定性字段——
    时间与地点。没有 `start_at` 就排不了「最近的活动」，也无法区分「即将开始」
    与「已结束」，而这两件事正是活动目录页面的全部意义。
    知识条目是一段可检索的文本，活动是一件在特定时间地点发生的事。

    三种来源（`source`）：
      - `manual`：管理员在页面上手动录入或编辑
      - `wechat_import`：管理员粘贴公众号链接，逐条抓取正文
        （复用 `DocumentService.scrape_wechat_url`）
      - `wechat_sync`：走微信公众号 API 批量拉取（需凭据，见 `app/services/wechat/`）

    三种来源写的是同一张表，页面上的展示与筛选完全一致；
    来源只影响字段的初始填充，不影响后续编辑。
    """

    __tablename__ = "activities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(300), nullable=False)
    # 列表页展示的一句话摘要，可为空（此时前端截取 content）。
    summary = Column(String(500))
    content = Column(Text)

    # 活动时间。start_at 建索引：列表默认按它排序，「即将开始」也靠它筛选。
    start_at = Column(DateTime, index=True)
    end_at = Column(DateTime)
    # 全天活动没有具体时刻，用它区分「09:00 开始」与「当天开始」。
    all_day = Column(Boolean, default=False)

    location = Column(String(200))
    organizer = Column(String(200))
    # 讲座 / 展览 / 读书会 / 培训 / 竞赛 / 其他
    kind = Column(String(30), default="其他", index=True)
    registration_url = Column(String(500))
    cover_image_url = Column(String(500))

    # 取值：manual / wechat_import / wechat_sync
    source = Column(String(20), default="manual", nullable=False, index=True)
    source_url = Column(String(500))
    # published / draft / cancelled —— 学生只看得到 published。
    status = Column(String(20), default="published", nullable=False, index=True)

    # AI 整理

    # `content` 存放整理后的正文；`content_raw` 永远保留抓取到的原文。
    # AI 改写不得销毁来源：整理可能改错，没有原文就无法复核。
    content_raw = Column(Text)
    # 取值：pending / running / done / failed / skipped
    refine_status = Column(String(20), default="pending", index=True)
    refined_at = Column(DateTime)
    refine_provider = Column(String(20))
    # AI 自报的不确定之处（哪些字段没找到、哪里存疑），直接展示给管理员
    refine_notes = Column(Text)
    # 每个字段的原文依据 {"start_at": "...原文片段...", ...}
    field_evidence = Column(JSON)
    # 回填校验结果 {"start_at": true/false, ...} —— false 表示依据在原文里找不到
    field_verified = Column(JSON)
    # AI 自报的置信度 {"start_at": "high"/"medium"/"low", ...}
    field_confidence = Column(JSON)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class LatestNews(Base):
    """从图书馆官网三个栏目同步的最新消息。"""

    __tablename__ = "latest_news"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String(20), nullable=False, index=True)  # 取值：latest / notice / lecture
    title = Column(String(500), nullable=False)
    summary = Column(Text)
    content = Column(Text)
    # 官网正文的结构化 HTML（表格 / 图片 / 段落）。`content` 仍是纯文本，
    # 供 AI 审核与检索使用；详情页用本列保留源网页结构。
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
    """持久化最近同步状态，便于页面和运维查看自动同步结果。"""

    __tablename__ = "latest_news_sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trigger = Column(String(20), nullable=False)  # 取值：scheduled / manual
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
    """同步任务的管理端覆盖配置；不存在记录时使用环境变量默认值。"""

    __tablename__ = "sync_settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task = Column(String(40), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=True)
    interval_hours = Column(Float, nullable=False)
    months = Column(Integer)
    updated_by = Column(String(100))
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class SyncRun(Base):
    """通用同步运行记录；最新消息仍使用自己的 `latest_news_sync_runs`。"""

    __tablename__ = "sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task = Column(String(40), nullable=False, index=True)
    trigger = Column(String(20), nullable=False, default="manual")  # scheduled / manual
    status = Column(String(20), nullable=False, default="running", index=True)
    started_at = Column(DateTime, nullable=False, default=now_local_naive, index=True)
    finished_at = Column(DateTime)
    summary = Column(JSON, default=dict)
    error = Column(Text)

    __table_args__ = (Index("ix_sync_runs_task_started", "task", "started_at"),)


class ReadingArticle(Base):
    """官网阅读活动栏目的一篇文章（档案条目，不是排期活动）。

    这里只保存标题、专题、发布日期和原文链接：官网列表页本身就是资讯流，
    发布日期不等于活动时间，不能把它写进 `Activity.start_at`。
    """

    __tablename__ = "reading_articles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_key = Column(String(80), nullable=False, index=True)
    project_label = Column(String(100), nullable=False)
    title = Column(String(500), nullable=False)
    summary = Column(Text)
    published_at = Column(Date, index=True)
    source_url = Column(String(1000), nullable=False, unique=True)
    # 微信公众号等站外链接只保留外链，不抓正文。
    is_external = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=now_local_naive)
    updated_at = Column(DateTime, default=now_local_naive, onupdate=now_local_naive)


class AiAnalysis(Base):
    """AI 解读层的缓存。

    设计约束：事实由确定性计算产出，AI 只写解读。数字永远来自 SQL 聚合，
    LLM 只是把已经算准的数字讲成人话——所以幻觉没有藏身之处，
    输出里出现的数字还要和输入事实做回填校验。

    缓存键是 `(scope, subject_key)`，`fingerprint` 是输入事实的哈希：
    数据一变指纹就变，旧解读自动失效，页面不会展示基于过期数据的结论。
    """

    __tablename__ = "ai_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 取值：space / reader / dashboard / acquisition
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
    created_at = Column(DateTime, default=now_local_naive)

    __table_args__ = (UniqueConstraint("scope", "subject_key", name="uq_ai_analysis_scope_subject"),)

"""数据库会话与建表/迁移。

只支持 SQLite：`DATABASE_URL` 必须是 `sqlite+aiosqlite://`，其他方言在 import
时直接失败，而不是静默降级。SQLite 是单写者，所以连接池用 `NullPool`——
每个会话各自持有一条短连接，避免一个句柄被多个任务共享。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import DATABASE_URL


logger = logging.getLogger(__name__)

DATABASE_DIALECT = make_url(DATABASE_URL).get_backend_name()

if DATABASE_DIALECT != "sqlite":
    raise RuntimeError(
        f"This project is SQLite-only, but DATABASE_URL points at {DATABASE_DIALECT!r}.\n"
        f"  Got: {DATABASE_URL}\n"
        "  Expected something like: sqlite+aiosqlite:///./data/library.db\n"
        "  Unset DATABASE_URL to use the default, or fix it in backend/.env."
    )

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    poolclass=NullPool,
    pool_pre_ping=True,
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """逐连接的 SQLite 设置。五条 PRAGMA 一条都不能删。

    `foreign_keys`：SQLite 默认不强制外键，且按连接生效。

    `temp_store=MEMORY`：把 SQLite 的临时 b-tree 放在内存里，而不是系统临时目录下的
    文件。缺了它，大事务（批量导入开放数据时实测约 1.5 万行一次提交）会在临时目录
    不可用或只读的机器上失败并报 `sqlite3.OperationalError: unable to open database
    file`——错误信息指向数据库文件，真实原因却在临时存储。洞察类查询的排序与分组
    也一并受益。

    `journal_mode=WAL`：默认的 rollback-journal 模式下一个写者会阻塞所有读者。
    一次重写入会让不相干的请求报 `database is locked`，连只需要
    `SELECT ... FROM users` 的登录都失败——馆藏分析把库锁死时就是这样
    （见 `collection_insight_service`）。WAL 允许读者与单个写者并发，慢写入只拖慢自己。

    `busy_timeout=15000`：等锁最多 15 秒，而不是 Python 默认的 5 秒——
    对一个还没写完的写入来说 5 秒太短。

    `synchronous=NORMAL`：WAL 的推荐搭配。既保住应用崩溃（本项目现实中的失败模式）
    下的持久性，又省掉每次提交的 fsync。
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA busy_timeout=15000")
    # journal_mode 会持久化在数据库文件里；逐连接设置无害，还让新库在首次连接时
    # 就采用它。
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn) -> None:
    """给存量表补缺失的列与索引。

    轻量迁移替代品，必须保留：用户手上存在建表更早的 SQLite 库，而
    `create_all` 只创建缺失的表，既不加列也不补索引。
    """
    from sqlalchemy import inspect

    async def get_column_names(table_name: str) -> set[str]:
        columns = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_columns(table_name))
        return {c["name"] for c in columns}

    users_cols = await get_column_names("users")
    if "major" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN major VARCHAR(100)"))
    if "grade" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN grade VARCHAR(20)"))

    regs_cols = await get_column_names("regulations")
    if "is_vectorized" not in regs_cols:
        await conn.execute(text("ALTER TABLE regulations ADD COLUMN is_vectorized BOOLEAN DEFAULT 0"))

    entries_cols = await get_column_names("knowledge_entries")
    if "status" not in entries_cols:
        await conn.execute(
            text("ALTER TABLE knowledge_entries ADD COLUMN status VARCHAR(20) DEFAULT 'completed'")
        )
    if "vectorization_version" not in entries_cols:
        await conn.execute(
            text("ALTER TABLE knowledge_entries ADD COLUMN vectorization_version INTEGER DEFAULT 0")
        )

    # chat_messages：对话「参考 N 条来源」面板用的结构化 RAG 引用
    messages_cols = await get_column_names("chat_messages")
    if "sources" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN sources JSON"))
    # 附件名：刷新后仍要能看到「这条消息带过哪个文件」，见 ChatMessage.attachment_name。
    if "attachment_name" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN attachment_name VARCHAR(200)"))
    # 思考内容与耗时：同样要能回放，否则刷新后「已思考」整块消失。
    if "reasoning" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN reasoning TEXT"))
    if "reasoning_seconds" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN reasoning_seconds INTEGER"))
    # 结构化工具步骤（历史回放），替代只写不读且塞了模型内部内容的 tools_used。
    if "tool_steps" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN tool_steps JSON"))

    # chat_sessions: `user_id` 是建表之后才加进模型的列（ChatSession.user_id，带 index）。
    # `create_all` 只建缺失的表、绝不给已有表补列，所以早于该变更的存量库会在首次写入
    # 会话时报 `table chat_sessions has no column named user_id`。这一列是索引列，
    # 索引同样要补，否则存量库按用户查会话会退化成全表扫描。
    sessions_cols = await get_column_names("chat_sessions")
    if "user_id" not in sessions_cols:
        await conn.execute(text("ALTER TABLE chat_sessions ADD COLUMN user_id INTEGER"))
    await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chat_sessions_user_id ON chat_sessions (user_id)"))

    # books: 图书馆开放数据导入需要书目记录号与索书号。
    # marc_no 是导入的幂等键，因此需要唯一索引；存量行全为 NULL，SQLite 允许
    # 唯一索引中存在多个 NULL，所以无需回填。
    books_cols = await get_column_names("books")
    if "marc_no" not in books_cols:
        await conn.execute(text("ALTER TABLE books ADD COLUMN marc_no VARCHAR(64)"))
    await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_books_marc_no ON books (marc_no)"))
    if "call_no" not in books_cols:
        await conn.execute(text("ALTER TABLE books ADD COLUMN call_no VARCHAR(64)"))
    await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_books_call_no ON books (call_no)"))

    # borrowing_records 上 `book_id` 的索引。
    #
    # `create_all` 只建缺失的表，不会给已有表补索引，所以存量库必须在这里补。
    # 回归绊线：缺了它时实测过——`collection_insight_service._idle_counts` 在
    # 453,255 册馆藏上做
    # `NOT EXISTS(... WHERE borrowing_records.book_id = books.id)`，而
    # `borrowing_records` 只有 user_id 索引，QUERY PLAN 是
    # `SCAN books (453,255 行) / CORRELATED SCALAR SUBQUERY / SCAN borrowing_records`。
    #   1) 无索引：单条 38.87 秒、两条 76 秒
    #   2) 有索引：0.09 秒（快约 457 倍），且索引构建只花 0.01 秒
    # 这条路径是对话工具 `collection_insights` 每轮都会走的，所以它同时也是一处
    # 「一次提问阻塞数据库 99 秒」的根因。
    await conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_borrowing_records_book_id ON borrowing_records (book_id)")
    )

    # latest_news: 最新消息正文的结构化 HTML。旧行没有这一列时先补空，
    # 之后由同步流程按需回填；不回填也能退回 content 纯文本。
    latest_news_cols = await get_column_names("latest_news")
    if "content_html" not in latest_news_cols:
        await conn.execute(text("ALTER TABLE latest_news ADD COLUMN content_html TEXT"))

    # activities: AI 整理所需的列。
    #
    # 这一组必须走迁移：`activities` 表早已建出来，而
    # `Base.metadata.create_all` 只创建缺失的表，绝不会给已有表加列。
    # 缺了这一段，任何存量库都会在第一次插入活动时撞上
    # `table activities has no column named content_raw`。
    activities_cols = await get_column_names("activities")
    if activities_cols:
        for column, ddl in (
            ("content_raw", "TEXT"),
            ("refine_status", "VARCHAR(20) DEFAULT 'pending'"),
            ("refined_at", "DATETIME"),
            ("refine_provider", "VARCHAR(20)"),
            ("refine_notes", "TEXT"),
            ("field_evidence", "JSON"),
            ("field_verified", "JSON"),
            ("field_confidence", "JSON"),
        ):
            if column not in activities_cols:
                await conn.execute(text(f"ALTER TABLE activities ADD COLUMN {column} {ddl}"))
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_activities_refine_status ON activities (refine_status)")
        )

    # 检索与馆藏分析路径补的索引。`create_all` 只建缺失的表，已有表上的新索引必须走这里，
    # 否则老库上的这些查询会一直做全表扫描（`books.title` 被编目重复的 GROUP BY 与
    # 关联计数用到；`knowledge_triples.predicate` 是图谱筛选下推 SQL 的过滤列）。
    for ddl in (
        "CREATE INDEX IF NOT EXISTS ix_books_title ON books (title)",
        "CREATE INDEX IF NOT EXISTS ix_books_location_id ON books (location_id)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_triples_predicate ON knowledge_triples (predicate)",
    ):
        await conn.execute(text(ddl))

    # `special_collection_items.source_url` 是导入的幂等键（`libdata:scholar:<姓名>` /
    # `demo:…`），必须唯一，否则重复导入会造出两份学者档案。
    #
    # 建之前先查历史重复：直接 `CREATE UNIQUE INDEX` 撞上有重复的库时，应用会在启动
    # 阶段失败，而且报错只说索引建不起来，不说哪几条重复。这里改为把清单报出来并跳过，
    # 让管理员清理后再重启 —— 启动失败不该是唯一可能的结果。
    duplicated = (
        await conn.execute(
            text(
                "SELECT source_url, COUNT(*) FROM special_collection_items "
                "WHERE source_url IS NOT NULL "
                "GROUP BY source_url HAVING COUNT(*) > 1 ORDER BY COUNT(*) DESC LIMIT 20"
            )
        )
    ).all()
    if duplicated:
        logger.error(
            "special_collection_items.source_url 有 %d 组重复，未建唯一索引；"
            "请清理这些条目后重启（导入幂等键要求唯一）：%s",
            len(duplicated),
            ", ".join(f"{row[0]}×{row[1]}" for row in duplicated),
        )
    else:
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_special_collection_items_source_url "
                "ON special_collection_items (source_url)"
            )
        )


async def init_database() -> None:
    """建缺失的表，然后给存量表补列与索引。"""
    from app.database.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database() -> None:
    """释放连接池。"""
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：给出一个事务边界的 `AsyncSession`。"""
    async with async_session() as session:
        yield session

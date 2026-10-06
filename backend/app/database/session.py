"""Async database session management.

SQLite only. ``DATABASE_URL`` must be a ``sqlite+aiosqlite://`` URL; anything
else fails fast at import time rather than silently degrading. Postgres/MySQL
support was removed along with the extra services it required.

SQLite is single-writer, so the connection pool is ``NullPool`` — each session
gets its own short-lived connection, avoiding cross-task sharing of one handle.
"""

from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import DATABASE_URL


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
    """Per-connection SQLite settings.

    ``foreign_keys``: SQLite does not enforce foreign keys unless asked to, per
    connection.

    ``temp_store=MEMORY``: keep SQLite's temporary b-tree storage in memory rather
    than in files under the OS temp directory. Without it, a large single
    transaction (seen while bulk-importing the library's open data: ~15k rows in
    one commit) fails with ``sqlite3.OperationalError: unable to open database
    file`` on machines where the temp directory is unavailable or read-only —
    an error that misleadingly points at the database file rather than at temp
    storage. Sorting and grouping for the insights queries benefit too.

    ``journal_mode=WAL``: **the default rollback-journal mode lets one writer block
    every reader.** A heavy write therefore made unrelated requests fail with
    ``database is locked`` — including login, which only needs
    ``SELECT ... FROM users``. That is exactly what happened when the collection
    analysis pinned the database (see ``collection_insight_service``). WAL allows
    concurrent readers alongside one writer, so a slow write degrades only itself.

    ``busy_timeout=15000``: wait up to 15s for a lock instead of failing at the
    Python default (5s), which is short for a write that still has to finish.

    ``synchronous=NORMAL`` is the recommended pairing with WAL: it keeps durability
    against application crashes (the realistic failure mode here) while avoiding an
    fsync on every commit.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA busy_timeout=15000")
    # journal_mode persists in the database file; setting it per connection is
    # harmless and makes a fresh database adopt it on first connect.
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn) -> None:
    """Add columns to pre-existing tables when they are missing.

    A lightweight stand-in for a migration tool, kept because users have SQLite
    databases created before these columns existed.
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

    # chat_messages: structured RAG citations for the "参考 N 条来源" panel
    messages_cols = await get_column_names("chat_messages")
    if "sources" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN sources JSON"))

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

    # activities: AI 整理所需的列。
    #
    # 这一组是**必须**走迁移的：`activities` 表在本轮之前就已经建出来了，
    # 而 `Base.metadata.create_all` 只创建缺失的**表**，绝不会给已有表加列 ——
    # 缺了这一段，任何已有数据库的人在第一次插入活动时就会撞上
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


async def init_database() -> None:
    from app.database.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database() -> None:
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session

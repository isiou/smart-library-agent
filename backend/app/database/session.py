"""Async database session management.

Supports SQLite, PostgreSQL, and MySQL via DATABASE_URL env var.
"""

import os
from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import DATABASE_URL

DATABASE_DIALECT = make_url(DATABASE_URL).get_backend_name()
IS_SQLITE = DATABASE_DIALECT == "sqlite"

_engine_kwargs: dict = dict(
    echo=False,
    pool_pre_ping=True,
)

if IS_SQLITE:
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "5"))
    _engine_kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "10"))
    _engine_kwargs["pool_recycle"] = int(os.getenv("DB_POOL_RECYCLE", "3600"))

engine = create_async_engine(DATABASE_URL, **_engine_kwargs)


# Enable foreign key enforcement for SQLite (no-op for PostgreSQL/MySQL)
@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    if IS_SQLITE:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn):
    """Add columns to existing tables if they don't exist."""
    from sqlalchemy import inspect, text

    async def get_column_names(table_name: str) -> set[str]:
        columns = await conn.run_sync(
            lambda sync_conn: inspect(sync_conn).get_columns(table_name)
        )
        return {c["name"] for c in columns}

    # users: major, grade
    users_cols = await get_column_names("users")
    if "major" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN major VARCHAR(100)"))
    if "grade" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN grade VARCHAR(20)"))

    # regulations: is_vectorized
    regs_cols = await get_column_names("regulations")
    if "is_vectorized" not in regs_cols:
        boolean_default = "0" if IS_SQLITE else "false"
        await conn.execute(
            text(
                "ALTER TABLE regulations "
                f"ADD COLUMN is_vectorized BOOLEAN DEFAULT {boolean_default}"
            )
        )

    # knowledge_entries: status, vectorization_version
    entries_cols = await get_column_names("knowledge_entries")
    if "status" not in entries_cols:
        await conn.execute(
            text(
                "ALTER TABLE knowledge_entries "
                "ADD COLUMN status VARCHAR(20) DEFAULT 'completed'"
            )
        )
    if "vectorization_version" not in entries_cols:
        int_default = "0" if IS_SQLITE else "0"
        await conn.execute(
            text(
                "ALTER TABLE knowledge_entries "
                f"ADD COLUMN vectorization_version INTEGER DEFAULT {int_default}"
            )
        )


async def init_database():
    from app.database.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database():
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session

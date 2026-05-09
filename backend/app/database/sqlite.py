from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import DATABASE_URL

engine = create_async_engine(DATABASE_URL, echo=False)


# Enable foreign key enforcement for SQLite (no-op for PostgreSQL/MySQL)
@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    if DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn):
    """Add columns to existing tables if they don't exist."""
    from sqlalchemy import inspect, text

    inspector = await conn.run_sync(lambda c: inspect(c))
    users_cols = {
        c["name"] for c in await conn.run_sync(lambda c: inspector.get_columns("users"))
    }
    if "major" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN major VARCHAR(100)"))
    if "grade" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN grade VARCHAR(20)"))
    regs_cols = {
        c["name"]
        for c in await conn.run_sync(lambda c: inspector.get_columns("regulations"))
    }
    if "is_vectorized" not in regs_cols:
        await conn.execute(
            text("ALTER TABLE regulations ADD COLUMN is_vectorized BOOLEAN DEFAULT 0")
        )


# 数据库初始化和关闭函数
async def init_database():
    from app.database.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database():
    await engine.dispose()


# 获取数据库会话的依赖项函数
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session

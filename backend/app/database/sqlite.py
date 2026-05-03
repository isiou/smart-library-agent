from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import SQLITE_DB_PATH

# 创建异步数据库引擎
engine = create_async_engine(f"sqlite+aiosqlite:///{SQLITE_DB_PATH}", echo=False)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn):
    """Add columns to existing tables if they don't exist."""
    from sqlalchemy import inspect, text

    inspector = await conn.run_sync(lambda c: inspect(c))
    users_cols = {c["name"] for c in await conn.run_sync(lambda c: inspector.get_columns("users"))}
    if "major" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN major VARCHAR(100)"))
    if "grade" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN grade VARCHAR(20)"))


# 数据库初始化和关闭函数
async def init_database():
    from app.database.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database():
    await engine.dispose()


# 获取数据库会话的依赖项函数
async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session

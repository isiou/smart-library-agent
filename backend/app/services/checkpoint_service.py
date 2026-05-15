import asyncio
import logging
import os
from urllib.parse import urlsplit, urlunsplit

from app.config import CHECKPOINT_BACKEND, CHECKPOINT_DB_PATH, CHECKPOINT_DB_URI

logger = logging.getLogger(__name__)


class CheckpointService:
    """Manages LangGraph checkpointer lifecycle.

    Uses AsyncSqliteSaver (default) or AsyncPostgresSaver for conversation state.
    thread_id = session_id provides per-session state isolation.

    Set CHECKPOINT_BACKEND="postgres" and CHECKPOINT_DB_URI for PostgreSQL.
    """

    _saver = None
    _conn = None
    _init_lock = asyncio.Lock()

    @classmethod
    async def get_saver(cls):
        """Return the shared async checkpointer, initializing if needed."""
        if cls._saver is not None:
            return cls._saver
        async with cls._init_lock:
            if cls._saver is not None:
                return cls._saver

            if CHECKPOINT_BACKEND.lower() == "postgres":
                return await cls._init_postgres()

            return await cls._init_sqlite()

    @classmethod
    async def _init_postgres(cls):
        import psycopg
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        from app.database.session import IS_SQLITE

        if IS_SQLITE:
            logger.warning(
                "CHECKPOINT_BACKEND=postgres while DATABASE_URL is SQLite: "
                "conversation checkpoints use CHECKPOINT_DB_URI (%s). "
                "Ensure this points to your intended Postgres instance.",
                cls._mask_uri(CHECKPOINT_DB_URI),
            )

        conn = await psycopg.AsyncConnection.connect(CHECKPOINT_DB_URI)
        try:
            await conn.set_autocommit(True)
            saver = AsyncPostgresSaver(conn)
            await saver.setup()
            await conn.set_autocommit(False)
        except Exception:
            await conn.set_autocommit(False)
            await conn.close()
            raise

        cls._conn = conn
        cls._saver = saver
        logger.info(
            "AsyncPostgresSaver initialized at %s", cls._mask_uri(CHECKPOINT_DB_URI)
        )
        return cls._saver

    @classmethod
    async def _init_sqlite(cls):
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        db_dir = os.path.dirname(CHECKPOINT_DB_PATH)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

        conn = await aiosqlite.connect(CHECKPOINT_DB_PATH)
        try:
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
        except Exception:
            await conn.close()
            raise

        cls._conn = conn
        cls._saver = saver
        logger.info("AsyncSqliteSaver initialized at %s", CHECKPOINT_DB_PATH)
        return cls._saver

    @classmethod
    async def reset(cls) -> None:
        """Close and clear the shared checkpointer (e.g. on shutdown)."""
        async with cls._init_lock:
            if cls._conn is not None:
                await cls._conn.close()
                cls._conn = None
                logger.debug("Checkpoint connection closed")
            cls._saver = None

    @staticmethod
    def _mask_uri(uri: str) -> str:
        parsed = urlsplit(uri)
        if not parsed.password:
            return uri
        username = parsed.username or ""
        hostname = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        netloc = f"{username}:***@{hostname}{port}"
        return urlunsplit(
            (parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
        )

import asyncio
import logging
import os

from app.config import CHECKPOINT_BACKEND, CHECKPOINT_DB_PATH

logger = logging.getLogger(__name__)


class CheckpointService:
    """Manages LangGraph checkpointer lifecycle.

    Uses AsyncSqliteSaver (persistent) for conversation state.
    thread_id = session_id provides per-session state isolation.

    Set CHECKPOINT_BACKEND="postgres" and install langgraph-checkpoint-postgres
    to switch to PostgreSQL when ready.
    """

    _saver = None
    _conn = None
    _init_lock = asyncio.Lock()

    @classmethod
    async def get_saver(cls):
        """Return the shared async checkpointer, initializing if needed."""
        async with cls._init_lock:
            if cls._saver is not None:
                return cls._saver

            if CHECKPOINT_BACKEND == "postgres":
                raise NotImplementedError(
                    "PostgreSQL checkpoint backend not yet configured. "
                    "Install langgraph-checkpoint-postgres and set CHECKPOINT_DB_URI."
                )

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

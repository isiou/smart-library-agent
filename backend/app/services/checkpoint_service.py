"""LangGraph checkpointer lifecycle.

SQLite-only: ``AsyncSqliteSaver`` persisted at ``data/checkpoints.db``.
``thread_id`` = chat session id, giving per-session state isolation.

(The former ``CHECKPOINT_BACKEND=postgres`` path, its URI rewriting and
credential masking were removed along with Postgres support.)
"""

from __future__ import annotations

import asyncio
import logging
import os

from app.config import CHECKPOINT_DB_PATH


logger = logging.getLogger(__name__)


class CheckpointService:
    """Owns the shared async checkpointer and its connection."""

    _saver = None
    _conn = None
    # Safe to construct at import time: since Python 3.10 asyncio primitives bind to
    # the running loop on first use, not at construction.
    _init_lock = asyncio.Lock()

    @classmethod
    async def get_saver(cls):
        """Return the shared async checkpointer, initialising it on first use."""
        if cls._saver is not None:
            return cls._saver

        async with cls._init_lock:
            if cls._saver is not None:
                return cls._saver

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
            logger.info("AsyncSqliteSaver initialised at %s", CHECKPOINT_DB_PATH)
            return cls._saver

    @classmethod
    async def delete_thread(cls, thread_id: str) -> None:
        """Delete all checkpoint rows for one conversation thread."""
        saver = await cls.get_saver()
        await saver.adelete_thread(thread_id)
        logger.debug("Cleared checkpoint for thread %s", thread_id)

    @classmethod
    async def reset(cls) -> None:
        """Close and clear the shared checkpointer (app shutdown)."""
        async with cls._init_lock:
            if cls._conn is not None:
                await cls._conn.close()
                cls._conn = None
                logger.debug("Checkpoint connection closed")
            cls._saver = None

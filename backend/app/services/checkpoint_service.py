"""LangGraph checkpointer 的生命周期。

只用 SQLite：`AsyncSqliteSaver` 落在 `data/checkpoints.db`。`thread_id` 不是裸的会话
id，而是按主体加过命名空间的 `guest:<sid>` / `user:<id>:<sid>`（构造在
`routers/chat.py`）—— 少了这层，未登录调用方就能指到别人的会话状态里。
"""

from __future__ import annotations

import asyncio
import logging
import os

from app.config import CHECKPOINT_DB_PATH


logger = logging.getLogger(__name__)


class CheckpointService:
    """持有共享的异步 checkpointer 及其连接。"""

    _saver = None
    _conn = None
    # 锁在 import 时构造就够了：Python 3.10 起 asyncio 原语在首次使用时才绑定事件循环，
    # 不要给它加懒初始化守卫。
    _init_lock = asyncio.Lock()

    @classmethod
    async def get_saver(cls):
        """返回共享的异步 checkpointer，首次使用时初始化。"""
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
        """删除某一个对话线程的全部 checkpoint 行。"""
        saver = await cls.get_saver()
        await saver.adelete_thread(thread_id)
        logger.debug("Cleared checkpoint for thread %s", thread_id)

    @classmethod
    async def reset(cls) -> None:
        """关闭并清空共享 checkpointer（应用关闭时调用）。"""
        async with cls._init_lock:
            if cls._conn is not None:
                await cls._conn.close()
                cls._conn = None
                logger.debug("Checkpoint connection closed")
            cls._saver = None

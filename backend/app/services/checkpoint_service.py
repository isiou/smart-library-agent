"""LangGraph 检查点生命周期管理"""

from __future__ import annotations

import asyncio
import logging
import os

from app.config import CHECKPOINT_DB_PATH


logger = logging.getLogger(__name__)


class CheckpointService:
    """共享异步检查点及其连接"""

    _saver = None
    _conn = None
    # 模块加载时构造 asyncio 锁
    _init_lock = asyncio.Lock()

    @classmethod
    async def get_saver(cls):
        """获取共享异步检查点

        Returns:
            处理结果
        """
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
            logger.info("异步检查点存储初始化于 %s", CHECKPOINT_DB_PATH)
            return cls._saver

    @classmethod
    async def delete_thread(cls, thread_id: str) -> None:
        """删除会话线程的全部检查点记录

        Args:
            thread_id: 文本结果
        """
        saver = await cls.get_saver()
        await saver.adelete_thread(thread_id)
        logger.debug("已清理线程 %s 的检查点", thread_id)

    @classmethod
    async def reset(cls) -> None:
        """关闭并清空共享检查点"""
        async with cls._init_lock:
            if cls._conn is not None:
                await cls._conn.close()
                cls._conn = None
                logger.debug("检查点连接已关闭")
            cls._saver = None

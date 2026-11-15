"""进程内后台协程登记：创建、异常兜底与关停。

领域服务只依赖本模块，不再反向 import `app.main`。
"""

from __future__ import annotations

import asyncio
import logging


logger = logging.getLogger(__name__)

_tasks: set[asyncio.Task] = set()


def track_background_task(coro) -> asyncio.Task:
    """登记一个后台协程，进程关闭时会被取消。

    Args:
        coro: 要登记运行的协程。
    """
    task = asyncio.create_task(coro)

    def _log_task_result(done: asyncio.Task) -> None:
        """任务完成时移出登记表，并兜底记录未捕获异常。"""
        _tasks.discard(done)
        if done.cancelled():
            return
        exc = done.exception()
        if exc is not None:
            logger.error("background task failed: %r", exc, exc_info=exc)

    _tasks.add(task)
    task.add_done_callback(_log_task_result)
    return task


async def shutdown_background_tasks() -> None:
    """取消全部在跑的后台协程并等待退出。"""
    for task in list(_tasks):
        task.cancel()
    if _tasks:
        await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()

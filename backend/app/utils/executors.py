"""后台专用有界线程池调度器"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import weakref
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from app.config import LLM_EXECUTOR_THREADS, LLM_TOTAL_TIMEOUT_SECONDS


logger = logging.getLogger(__name__)

# RAG 向量与检索专用有界线程池
_RAG_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")
# 重排模型专用单线程执行器
_RERANK_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")
# LLM 同步调用专用有界线程池
_LLM_EXECUTOR = ThreadPoolExecutor(max_workers=LLM_EXECUTOR_THREADS, thread_name_prefix="llm")
# 按事件循环隔离的 LLM 并发信号量映射
_LLM_SLOTS_BY_LOOP: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _llm_slots() -> asyncio.Semaphore:
    """获取当前事件循环绑定的 LLM 并发信号量"""
    loop = asyncio.get_running_loop()
    slots = _LLM_SLOTS_BY_LOOP.get(loop)
    if slots is None:
        slots = asyncio.Semaphore(max(1, LLM_EXECUTOR_THREADS * 4))
        _LLM_SLOTS_BY_LOOP[loop] = slots
    return slots


class LLMTimeoutError(RuntimeError):
    """LLM 调用超过总预算时抛出的用户友好异常"""


async def _run_in_pool[T](executor: ThreadPoolExecutor, fn: Callable[..., T], args: tuple, kwargs: dict) -> T:
    """将同步函数及其 ContextVar 上下文提交至指定线程池执行"""
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    return await loop.run_in_executor(executor, lambda: ctx.run(fn, *args, **kwargs))


async def run_rag[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在 RAG 专用线程池中执行同步检索或向量操作

    Args:
        fn: 同步目标函数
        *args: 位置参数
        **kwargs: 关键字参数
        args: 参数参数
        kwargs: 参数参数

    Returns:
        处理结果
    """
    return await _run_in_pool(_RAG_EXECUTOR, fn, args, kwargs)


async def run_rerank[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在重排专用单线程池中执行同步重排操作

    Args:
        fn: 同步目标函数
        *args: 位置参数
        **kwargs: 关键字参数
        args: 参数参数
        kwargs: 参数参数

    Returns:
        处理结果
    """
    return await _run_in_pool(_RERANK_EXECUTOR, fn, args, kwargs)


async def _run_in_llm_slot[T](fn: Callable[..., T], args: tuple, kwargs: dict) -> T:
    """获取 LLM 并发槽位并在专用线程池中受保护执行"""
    slots = _llm_slots()
    await slots.acquire()
    loop = asyncio.get_running_loop()
    # 复制 ContextVar 以向工作线程透传 request_id
    ctx = contextvars.copy_context()
    try:
        future = loop.run_in_executor(_LLM_EXECUTOR, lambda: ctx.run(fn, *args, **kwargs))
    except BaseException:
        slots.release()
        raise

    def _release(_future) -> None:
        """在任务结束回调中释放信号量槽位"""
        with contextlib.suppress(RuntimeError):
            slots.release()

    future.add_done_callback(_release)
    # 屏蔽取消信号使线程安全完成并由回调释放槽位
    return await asyncio.shield(future)


async def run_llm[T](fn: Callable[..., T], *args, timeout: float | None = None, **kwargs) -> T:
    """在 LLM 专用线程池中执行同步模型调用并应用总超时预算

    Args:
        fn: 同步目标函数
        *args: 位置参数
        timeout: 总超时秒数（小于等于 0 表示不限制）
        **kwargs: 关键字参数

    Returns:
        处理结果

    Raises:
        LLMTimeoutError: 调用超出指定总预算
    """
    budget = LLM_TOTAL_TIMEOUT_SECONDS if timeout is None else timeout
    if not budget or budget <= 0:
        try:
            return await _run_in_llm_slot(fn, args, kwargs)
        except TimeoutError as exc:
            raise LLMTimeoutError("AI 生成超时，请稍后重试。") from exc

    try:
        async with asyncio.timeout(budget):
            return await _run_in_llm_slot(fn, args, kwargs)
    except TimeoutError as exc:
        logger.warning("模型调用 %s 超过 %.1fs 预算", getattr(fn, "__name__", fn), budget)
        raise LLMTimeoutError("AI 生成超时，请稍后重试。") from exc


def shutdown_executors() -> None:
    """关闭所有后台线程池并取消排队任务"""
    _LLM_EXECUTOR.shutdown(wait=False, cancel_futures=True)
    _RAG_EXECUTOR.shutdown(wait=False, cancel_futures=True)
    _RERANK_EXECUTOR.shutdown(wait=False, cancel_futures=True)

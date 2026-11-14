"""后台线程执行器：把同步的 RAG/Chroma 与 LLM 调用隔离在独立有界线程池。"""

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

# RAG 用独立有界池，避免挂起的 Ollama 嵌入占住默认执行器、拖住登录与上传。
_RAG_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")
# 重排是 CPU 密集，单线程专池天然串行，并与 RAG 池分开避免互相排队。
_RERANK_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")
# LLM 调用单独一池：整理/解读/推广同时触发时不能挤占 PDF 解析与 bcrypt。
_LLM_EXECUTOR = ThreadPoolExecutor(max_workers=LLM_EXECUTOR_THREADS, thread_name_prefix="llm")
# 信号量限制已提交未完成的调用数，槽位在线程完成后释放；按事件循环懒创建，避免跨 loop 绑定。
_LLM_SLOTS_BY_LOOP: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _llm_slots() -> asyncio.Semaphore:
    """取当前事件循环的 LLM 并发信号量，没有就创建。"""
    loop = asyncio.get_running_loop()
    slots = _LLM_SLOTS_BY_LOOP.get(loop)
    if slots is None:
        slots = asyncio.Semaphore(max(1, LLM_EXECUTOR_THREADS * 4))
        _LLM_SLOTS_BY_LOOP[loop] = slots
    return slots


class LLMTimeoutError(RuntimeError):
    """LLM 调用超过总预算；消息可直接展示给用户。"""


async def run_rag[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在专用线程池里执行同步 RAG/Chroma 调用。

    Args:
        fn: 要执行的同步函数。
        *args: 传给 fn 的位置参数。
        **kwargs: 传给 fn 的关键字参数。
    """
    loop = asyncio.get_running_loop()
    # run_in_executor 不复制 contextvars，显式带入工作线程，池内日志才带得上 request_id。
    ctx = contextvars.copy_context()
    return await loop.run_in_executor(_RAG_EXECUTOR, lambda: ctx.run(fn, *args, **kwargs))


async def run_rerank[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在重排专用单线程池里执行同步重排调用，contextvars 传播对齐 `run_rag`。

    Args:
        fn: 要执行的同步函数。
        *args: 传给 fn 的位置参数。
        **kwargs: 传给 fn 的关键字参数。
    """
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    return await loop.run_in_executor(_RERANK_EXECUTOR, lambda: ctx.run(fn, *args, **kwargs))


async def _run_in_llm_slot[T](fn: Callable[..., T], args: tuple, kwargs: dict) -> T:
    """占一个 LLM 槽位后在专用池执行；槽位由 future 完成回调释放。"""
    slots = _llm_slots()
    await slots.acquire()
    loop = asyncio.get_running_loop()
    # 同 `run_rag`：contextvars 必须显式带入工作线程，LLM 超时告警才带得上 request_id。
    ctx = contextvars.copy_context()
    try:
        future = loop.run_in_executor(_LLM_EXECUTOR, lambda: ctx.run(fn, *args, **kwargs))
    except BaseException:
        slots.release()
        raise

    def _release(_future) -> None:
        """future 完成时释放 LLM 槽位。"""
        # 事件循环已关闭时槽位不再需要；吞掉释放失败即可。
        with contextlib.suppress(RuntimeError):
            slots.release()

    future.add_done_callback(_release)
    # shield：等待方超时只停止等待，工作线程继续跑，槽位仍由完成回调释放。
    return await asyncio.shield(future)


async def run_llm[T](fn: Callable[..., T], *args, timeout: float | None = None, **kwargs) -> T:
    """在 LLM 专用线程池里执行同步调用并施加总预算；超时只停止等待，工作线程跑到传输层超时。

    Args:
        fn: 要执行的同步函数。
        *args: 传给 fn 的位置参数。
        timeout: 总预算秒数，None 用 `LLM_TOTAL_TIMEOUT_SECONDS`，<=0 表示不额外限制。
        **kwargs: 传给 fn 的关键字参数。

    Raises:
        LLMTimeoutError: 超过总预算。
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
        logger.warning("LLM call %s exceeded %.1fs budget", getattr(fn, "__name__", fn), budget)
        raise LLMTimeoutError("AI 生成超时，请稍后重试。") from exc


def shutdown_executors() -> None:
    """进程退出时取消排队任务；运行中的线程由传输层超时自行结束。"""
    _LLM_EXECUTOR.shutdown(wait=False, cancel_futures=True)
    _RAG_EXECUTOR.shutdown(wait=False, cancel_futures=True)
    _RERANK_EXECUTOR.shutdown(wait=False, cancel_futures=True)

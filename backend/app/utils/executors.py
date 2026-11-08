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

# 默认执行器同时承载 PDF 解析、bcrypt 与 RAG。一次挂起的 Ollama 嵌入可能占住
# 线程 120 秒，进而把登录和上传一起拖住；RAG 自己用有界执行器，排队范围更小。
_RAG_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")
# 重排单独一池且只有 1 个线程：本地 CrossEncoder 是 CPU 密集（8 候选约 1.4s），
# 并发跑多份只会互相抢核，不会更快；单线程即天然串行。与 RAG 池分离后，
# 并发对话里等待 Ollama 的 Chroma 查询不再排在重排的 CPU 计算后面互相排队。
_RERANK_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")
# LLM 调用单独一池：整理/解读/推广同时触发时不能挤占 PDF 解析与 bcrypt。
_LLM_EXECUTOR = ThreadPoolExecutor(max_workers=LLM_EXECUTOR_THREADS, thread_name_prefix="llm")
# ThreadPoolExecutor 的队列无上限；用信号量限制“已提交但未完成”的调用数，
# 避免一次点击风暴把几百个任务排进同一个池。槽位在线程真正完成后释放，
# 不是等待方超时就释放 —— 否则超时请求会绕过并发上限。
#
# 信号量按事件循环懒创建：asyncio.Semaphore 绑定首次使用的事件循环，测试/脚本
# 会在多个 loop 里调用 run_llm，模块级单例会触发 “bound to a different loop”。
_LLM_SLOTS_BY_LOOP: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _llm_slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    slots = _LLM_SLOTS_BY_LOOP.get(loop)
    if slots is None:
        slots = asyncio.Semaphore(max(1, LLM_EXECUTOR_THREADS * 4))
        _LLM_SLOTS_BY_LOOP[loop] = slots
    return slots


class LLMTimeoutError(RuntimeError):
    """LLM 调用超过总预算；消息可直接展示给用户。"""


async def run_rag[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在专用线程池里执行同步 RAG/Chroma 调用。"""
    loop = asyncio.get_running_loop()
    # `run_in_executor` 不复制 contextvars：不带上下文提交，池内日志拿到的
    # request_id 一律是 "-"，按 request_id 过滤日志的排查路径对 RAG 告警全部失效。
    # 提交前拷贝一份，工作线程在拷贝的上下文里执行。
    ctx = contextvars.copy_context()
    return await loop.run_in_executor(_RAG_EXECUTOR, lambda: ctx.run(fn, *args, **kwargs))


async def run_rerank[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在重排专用线程池里执行同步重排调用。

    重排是纯 CPU 密集，单独一池且单线程串行；与 Chroma 查询（多为等待 Ollama
    的网络 I/O）分开后，两者不再互相排队。contextvars 传播对齐 `run_rag`。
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
        # 事件循环已关闭时槽位不再需要；吞掉释放失败即可。
        with contextlib.suppress(RuntimeError):
            slots.release()

    future.add_done_callback(_release)
    # shield：等待方超时/取消只停止等待，工作线程继续跑到 HTTP 层超时；
    # future 的完成回调仍会释放槽位。
    return await asyncio.shield(future)


async def run_llm[T](fn: Callable[..., T], *args, timeout: float | None = None, **kwargs) -> T:
    """在 LLM 专用线程池里执行同步调用，并施加总预算。

    线程不可取消：超时只停止等待，工作线程会一直跑到传输层超时为止。因此
    HTTP 客户端自身必须设置连接/读取超时（`document_service` 已设置），
    总预算只负责把“排队 + 重试”的最坏等待收敛到可读错误。

    `timeout=None` 时使用 `LLM_TOTAL_TIMEOUT_SECONDS`；<=0 表示不额外限制。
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

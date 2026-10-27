"""后台线程执行器：把同步的 RAG/Chroma 调用与默认线程池隔离。"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor


# 默认执行器同时承载 PDF 解析、bcrypt 与 RAG。一次挂起的 Ollama 嵌入可能占住
# 线程 120 秒，进而把登录和上传一起拖住；RAG 自己用有界执行器，排队范围更小。
_RAG_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")


async def run_rag[T](fn: Callable[..., T], *args, **kwargs) -> T:
    """在专用线程池里执行同步 RAG/Chroma 调用。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_RAG_EXECUTOR, lambda: fn(*args, **kwargs))

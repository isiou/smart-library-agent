"""嵌入调用的超时上界。

`client_kwargs` 是一个会被静默忽略也不报错的字典：键名写错、客户端不认这个键，
嵌入都照样构造成功，只是 Ollama 挂住时再没有上界 —— 每个请求往默认线程执行器里
压一个永不返回的线程，检索整体排队。所以这里断言两件事：配置传进去了，
以及 ollama 客户端真的把它落到 httpx 的 Timeout 上。
"""

from __future__ import annotations


import app  # noqa: F401  # isort: skip —— 必须先初始化 app 包规范化 NO_PROXY，见模块 docstring

import httpx
import ollama

from app.config import EMBEDDING_TIMEOUT_SECONDS
from app.services.embedding_service import EmbeddingService


def test_embedding_service_passes_timeout_to_both_clients():
    embeddings = EmbeddingService().embeddings

    assert embeddings.client_kwargs == {"timeout": EMBEDDING_TIMEOUT_SECONDS}
    assert embeddings.async_client_kwargs == {"timeout": EMBEDDING_TIMEOUT_SECONDS}


def test_ollama_client_maps_timeout_onto_httpx():
    """证明这个键不是摆设：ollama 客户端确实把它交给了 httpx。"""
    timeout = max(1, EMBEDDING_TIMEOUT_SECONDS // 4)

    sync_client = ollama.Client(host="http://127.0.0.1:11434", timeout=timeout)
    async_client = ollama.AsyncClient(host="http://127.0.0.1:11434", timeout=timeout)

    for client in (sync_client._client, async_client._client):
        assert isinstance(client, httpx.Client | httpx.AsyncClient)
        assert client.timeout == httpx.Timeout(timeout)

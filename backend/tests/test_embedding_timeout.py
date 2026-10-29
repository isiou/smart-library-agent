"""
嵌入调用的超时要真正落到 httpx 的 Timeout 上，`client_kwargs` 写错不会报错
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
    """
    证明这个键不是摆设：ollama 客户端确实把它交给了 httpx
    """
    timeout = max(1, EMBEDDING_TIMEOUT_SECONDS // 4)

    sync_client = ollama.Client(host="http://127.0.0.1:11434", timeout=timeout)
    async_client = ollama.AsyncClient(host="http://127.0.0.1:11434", timeout=timeout)

    for client in (sync_client._client, async_client._client):
        assert isinstance(client, httpx.Client | httpx.AsyncClient)
        assert client.timeout == httpx.Timeout(timeout)

"""嵌入服务：`OllamaEmbeddings`（默认 `bge-m3`）的线程安全单例。"""

import threading

from langchain_ollama import OllamaEmbeddings

from app.config import EMBEDDING_MODEL, EMBEDDING_TIMEOUT_SECONDS, OLLAMA_BASE_URL


class EmbeddingService:
    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        # 超时走 client_kwargs 交给 ollama 客户端，最终落到 httpx：Ollama 进程挂住时
        # 没有上界的调用会占死默认线程执行器里的线程，检索整体排队。
        timeout = {"timeout": EMBEDDING_TIMEOUT_SECONDS}
        self.embeddings = OllamaEmbeddings(
            model=EMBEDDING_MODEL,
            base_url=OLLAMA_BASE_URL,
            client_kwargs=timeout,
            async_client_kwargs=timeout,
        )

    @classmethod
    def get_instance(cls) -> "EmbeddingService":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def embed(self, text: str) -> list[float]:
        return self.embeddings.embed_query(text)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return self.embeddings.embed_documents(texts)

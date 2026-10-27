"""嵌入服务：`OllamaEmbeddings`（默认 `bge-m3`）的线程安全单例。"""

import logging
import threading

from app.config import (
    EMBEDDING_KEEP_ALIVE_SECONDS,
    EMBEDDING_MODEL,
    EMBEDDING_TIMEOUT_SECONDS,
    OLLAMA_BASE_URL,
)
from app.utils.runtime_status import embedding_status, set_embedding_status


logger = logging.getLogger(__name__)


class EmbeddingService:
    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        # 超时走 client_kwargs 交给 ollama 客户端，最终落到 httpx：Ollama 进程挂住时
        # 没有上界的调用会占死默认线程执行器里的线程，检索整体排队。
        timeout = {"timeout": EMBEDDING_TIMEOUT_SECONDS}
        keep_alive = EMBEDDING_KEEP_ALIVE_SECONDS if EMBEDDING_KEEP_ALIVE_SECONDS != 0 else None
        # 惰性导入：健康检查与静态页面不需要为了探活加载 langchain_ollama。
        from langchain_ollama import OllamaEmbeddings

        self.embeddings = OllamaEmbeddings(
            model=EMBEDDING_MODEL,
            base_url=OLLAMA_BASE_URL,
            client_kwargs=timeout,
            async_client_kwargs=timeout,
            keep_alive=keep_alive,
        )

    @classmethod
    def get_instance(cls) -> "EmbeddingService":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def warm_up(cls) -> None:
        """在后台线程里加载模型并保持常驻。

        `get_instance().embed` 会真实发起一次 Ollama 请求；失败只记日志，
        不影响服务启动（离线机器仍然可以浏览馆藏与非检索页面）。
        """
        try:
            cls.get_instance().embed("预热")
        except Exception as exc:
            set_embedding_status(False, exc)
            logger.warning("嵌入模型预热失败；首次检索会承担加载耗时", exc_info=True)

    @classmethod
    def is_ready(cls) -> bool:
        """返回最近一次嵌入是否成功；供健康检查读取。"""
        return embedding_status()[0]

    @classmethod
    def last_error(cls) -> str | None:
        """返回最近一次嵌入失败摘要。"""
        return embedding_status()[1]

    def embed(self, text: str) -> list[float]:
        try:
            result = self.embeddings.embed_query(text)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        try:
            result = self.embeddings.embed_documents(texts)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

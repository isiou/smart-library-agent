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
    """`OllamaEmbeddings` 的线程安全单例封装。"""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        # 超时经 client_kwargs 落到 httpx，避免 Ollama 挂住时占死线程执行器。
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
        """返回共享实例，首次使用时创建。"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def warm_up(cls) -> None:
        """发起一次真实嵌入以加载模型并保持常驻，失败只记日志。"""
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
        """嵌入单条文本并更新运行状态。"""
        try:
            result = self.embeddings.embed_query(text)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """批量嵌入文本并更新运行状态。"""
        try:
            result = self.embeddings.embed_documents(texts)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

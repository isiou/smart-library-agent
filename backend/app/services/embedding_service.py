"""嵌入模型单例与运行状态管理"""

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
    """嵌入模型线程安全单例封装"""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        # 经 client_kwargs 设置超时以释放卡住的线程
        """初始化信息"""
        timeout = {"timeout": EMBEDDING_TIMEOUT_SECONDS}
        keep_alive = EMBEDDING_KEEP_ALIVE_SECONDS if EMBEDDING_KEEP_ALIVE_SECONDS != 0 else None
        # 惰性导入以避免探活时加载重依赖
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
        """获取共享嵌入模型实例

        Returns:
            处理结果
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def warm_up(cls) -> None:
        """发起真实嵌入以加载模型并保持常驻"""
        try:
            cls.get_instance().embed("预热")
        except Exception as exc:
            set_embedding_status(False, exc)
            logger.warning("嵌入模型预热失败；首次检索会承担加载耗时", exc_info=True)

    @classmethod
    def is_ready(cls) -> bool:
        """读取最近一次嵌入是否成功

        Returns:
            布尔结果
        """
        return embedding_status()[0]

    @classmethod
    def last_error(cls) -> str | None:
        """读取最近一次嵌入失败摘要

        Returns:
            处理结果
        """
        return embedding_status()[1]

    def embed(self, text: str) -> list[float]:
        """嵌入单条文本并更新运行状态

        Args:
            text: 文本结果

        Returns:
            处理结果
        """
        try:
            result = self.embeddings.embed_query(text)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """批量嵌入文本并更新运行状态

        Args:
            texts: 参数值

        Returns:
            处理结果
        """
        try:
            result = self.embeddings.embed_documents(texts)
        except Exception as exc:
            set_embedding_status(False, exc)
            raise
        set_embedding_status(True)
        return result

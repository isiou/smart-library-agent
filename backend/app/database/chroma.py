"""ChromaDB 客户端单例与集合管理"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from app.config import CHROMA_PERSIST_DIR


if TYPE_CHECKING:
    import chromadb


logger = logging.getLogger(__name__)

_client = None
_client_lock = threading.Lock()


def get_chroma_client() -> chromadb.PersistentClient:
    """获取进程内 ChromaDB 持久化客户端单例

    Returns:
        处理结果
    """
    global _client
    if _client is None:
        # 双重检查锁保证并发初始化仅创建单一实例
        with _client_lock:
            if _client is None:
                import chromadb
                from chromadb.config import Settings

                _client = chromadb.PersistentClient(
                    path=CHROMA_PERSIST_DIR,
                    settings=Settings(anonymized_telemetry=False),
                )
    return _client


def get_or_create_collection(name: str):
    """获取或创建指定名称的向量集合

    Args:
        name: 集合名称，取值来自 `COLLECTIONS`

    Returns:
        处理结果
    """
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


# 预初始化向量集合清单
COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "regulations": "规章制度",
    # 独立特藏集合避免与通用知识库条目混排稀释
    "special_collections": "特藏数字人文资源",
}


def init_chromadb():
    """预创建全部预定义向量集合"""
    client = get_chroma_client()
    for name in COLLECTIONS:
        client.get_or_create_collection(name=name)


def close_chromadb():
    """关闭并释放进程内 ChromaDB 客户端"""
    global _client
    with _client_lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:
                logger.exception("Error closing ChromaDB client")
            finally:
                _client = None

"""ChromaDB 客户端与集合清单：客户端是同步 API，调用方必须经 `run_rag` 专用线程池，进程内只保留一个实例。"""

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
    """返回进程内唯一的 ChromaDB 客户端；模块导入时不加载 chromadb。"""
    global _client
    if _client is None:
        # 双重检查加锁：并发首次调用只建一个客户端。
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
    """按名字取集合，不存在时创建。

    Args:
        name: 集合名，取自 `COLLECTIONS`。
    """
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


# 会被 `init_chromadb` 预创建的集合，清单必须与真实读写方一致，目前只有这三个。
COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "regulations": "规章制度",
    # 特藏独立于 knowledge_entries：检索按集合限定，避免与通用条目互相稀释。
    "special_collections": "特藏数字人文资源",
}


def init_chromadb():
    """启动时预创建 `COLLECTIONS` 里的集合。"""
    client = get_chroma_client()
    for name in COLLECTIONS:
        client.get_or_create_collection(name=name)


def close_chromadb():
    """关闭并释放进程内客户端。"""
    global _client
    with _client_lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:
                logger.exception("Error closing ChromaDB client")
            finally:
                _client = None

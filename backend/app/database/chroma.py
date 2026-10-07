"""ChromaDB 客户端与集合清单。

客户端是同步 API，调用方必须用 `asyncio.to_thread` 下放，否则会阻塞事件循环。
进程内只保留一个客户端实例，关闭动作由 `_client_lock` 保护。
"""

import logging
import threading

import chromadb
from chromadb.config import Settings

from app.config import CHROMA_PERSIST_DIR


logger = logging.getLogger(__name__)

_client = None
_client_lock = threading.Lock()


def get_chroma_client() -> chromadb.PersistentClient:
    global _client
    if _client is None:
        # 双重检查加锁：并发首次调用只建一个客户端。
        with _client_lock:
            if _client is None:
                _client = chromadb.PersistentClient(
                    path=CHROMA_PERSIST_DIR,
                    settings=Settings(anonymized_telemetry=False),
                )
    return _client


def get_or_create_collection(name: str):
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


# 会被 `init_chromadb` 预创建的集合。检索只走 knowledge_entries / regulations /
# special_collections，所以只有这三个值得在启动时建出来。
#
# `book_info` 与 `faq` 已移除：两者在代码里都没有写入方也没有读取方，磁盘上残留的
# 空集合不再被创建（目录由单独的清理步骤删除，这里不动）。
COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "regulations": "规章制度",
    # 特藏（Tier 2.5）：闽南地方文献、红树学人档案、语言文化资料。
    # 独立于 knowledge_entries —— 检索是按集合限定的，特藏查询不该被通用条目稀释，
    # 反之亦然。
    "special_collections": "特藏数字人文资源",
}


def init_chromadb():
    client = get_chroma_client()
    for name in COLLECTIONS:
        client.get_or_create_collection(name=name)


def close_chromadb():
    global _client
    with _client_lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:
                logger.exception("Error closing ChromaDB client")
            finally:
                _client = None

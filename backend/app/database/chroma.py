"""ChromaDB 客户端与集合清单。

客户端是同步 API，调用方必须经 `app.utils.executors.run_rag` 的专用线程池调用，
否则会占住默认执行器并拖慢登录与上传。进程内只保留一个客户端实例，关闭动作由
`_client_lock` 保护。
"""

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
    """按名字取集合，不存在时创建。"""
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


# 会被 `init_chromadb` 预创建的集合。检索只走 knowledge_entries / regulations /
# special_collections，所以只有这三个值得在启动时建出来。
#
# 回归绊线：集合清单必须与真实读写方一致。`book_info` 与 `faq` 既没有写入方也
# 没有读取方，不要把空集合再加回来（磁盘残留目录由单独的清理步骤删除，这里不动）。
COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "regulations": "规章制度",
    # 特藏：闽南地方文献、红树学人档案、语言文化资料。
    # 独立于 knowledge_entries——检索按集合限定，特藏查询不该被通用条目稀释，反之亦然。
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

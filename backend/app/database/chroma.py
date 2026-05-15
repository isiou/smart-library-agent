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


COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "book_info": "图书描述和元数据",
    "regulations": "规章制度",
    "faq": "常见问答",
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

import chromadb
from chromadb.config import Settings

from app.config import CHROMA_PERSIST_DIR

_client = None


# 获取全局的 ChromaDB 客户端实例
def get_chroma_client() -> chromadb.PersistentClient:
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(
            path=CHROMA_PERSIST_DIR,
            settings=Settings(anonymized_telemetry=False),
        )
    return _client


# 获取或创建一个 ChromaDB 集合
def get_or_create_collection(name: str):
    client = get_chroma_client()
    return client.get_or_create_collection(name=name)


# 集合名称常量定义
COLLECTIONS = {
    "knowledge_entries": "通用知识库",
    "book_info": "图书描述和元数据",
    "regulations": "规章制度",
    "faq": "常见问答",
}


# 初始化 ChromaDB
def init_chromadb():
    client = get_chroma_client()
    for name in COLLECTIONS:
        client.get_or_create_collection(name=name)


# 关闭 ChromaDB 客户端连接
def close_chromadb():
    global _client
    if _client is not None:
        # 关闭客户端连接
        _client = None

import os

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)
SQLITE_DB_PATH = os.path.join(PROJECT_DIR, "data", "library.db")
CHROMA_PERSIST_DIR = os.path.join(PROJECT_DIR, "data", "chroma_db")
UPLOAD_DIR = os.path.join(PROJECT_DIR, "uploads")

DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = 5
RAG_RERANK_TOP_K = 3

os.makedirs(os.path.dirname(SQLITE_DB_PATH), exist_ok=True)
os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

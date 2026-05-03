import os

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://hf-mirror.com")

# Apply HF mirror before any huggingface_hub imports
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)
SQLITE_DB_PATH = os.path.join(PROJECT_DIR, "data", "library.db")
CHROMA_PERSIST_DIR = os.path.join(PROJECT_DIR, "data", "chroma_db")
CHECKPOINT_DB_PATH = os.path.join(PROJECT_DIR, "data", "checkpoints.db")
UPLOAD_DIR = os.path.join(PROJECT_DIR, "uploads")

DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = 5
RAG_RERANK_TOP_K = 3
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50"))
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173")
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")

SECRET_KEY = os.getenv("SECRET_KEY", "09d25e094faa6ca2556c818166b7a9563b93f7099f6f0f4caa6cf63b88e8d3e7")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters % and _ in user input."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def ensure_directories():
    os.makedirs(os.path.dirname(SQLITE_DB_PATH), exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)

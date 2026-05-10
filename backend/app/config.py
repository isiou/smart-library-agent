import logging
import os

# .env
try:
    from dotenv import load_dotenv

    _env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    load_dotenv(os.path.abspath(_env_path), override=False)
except ImportError:
    pass

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://hf-mirror.com")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)
SQLITE_DB_PATH = os.path.join(PROJECT_DIR, "data", "library.db")
CHROMA_PERSIST_DIR = os.path.join(PROJECT_DIR, "data", "chroma_db")
CHECKPOINT_DB_PATH = os.path.join(PROJECT_DIR, "data", "checkpoints.db")
UPLOAD_DIR = os.path.join(PROJECT_DIR, "uploads")

# Database URL — defaults to SQLite; set DATABASE_URL for PostgreSQL/MySQL
#   PostgreSQL: postgresql+asyncpg://user:pass@host:5432/dbname
#   MySQL:      mysql+aiomysql://user:pass@host:3306/dbname
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")

# Checkpoint backend — "sqlite" (default) or "postgres"
CHECKPOINT_BACKEND = os.getenv("CHECKPOINT_BACKEND", "sqlite")

# SearXNG for online search
SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")


def _default_checkpoint_db_uri() -> str:
    """Return a psycopg-compatible URI for LangGraph's PostgreSQL saver."""
    if DATABASE_URL.startswith("postgresql+asyncpg://"):
        return DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)
    if DATABASE_URL.startswith("postgres+asyncpg://"):
        return DATABASE_URL.replace("postgres+asyncpg://", "postgresql://", 1)
    if DATABASE_URL.startswith(("postgresql://", "postgres://")):
        return DATABASE_URL
    return "postgresql://postgres:library123@localhost:5432/library"


# Checkpoint PostgreSQL URI (only used when CHECKPOINT_BACKEND=postgres)
CHECKPOINT_DB_URI = os.getenv("CHECKPOINT_DB_URI") or _default_checkpoint_db_uri()

# RAG config
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = 10
RAG_RERANK_TOP_K = 5
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50"))
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173")

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")

# --- LLM config ---
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.7"))

# --- DeepSeek API config ---
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MAX_INPUT_CHARS = int(os.getenv("DEEPSEEK_MAX_INPUT_CHARS", "100000"))
DEEPSEEK_CHUNK_SIZE = int(os.getenv("DEEPSEEK_CHUNK_SIZE", "80000"))
DEEPSEEK_CHUNK_OVERLAP = int(os.getenv("DEEPSEEK_CHUNK_OVERLAP", "1000"))

# --- Ollama refine config ---
REFINE_CHUNK_SIZE = int(os.getenv("REFINE_CHUNK_SIZE", "2000"))
REFINE_CHUNK_OVERLAP = int(os.getenv("REFINE_CHUNK_OVERLAP", "100"))
MAX_LLM_INPUT_CHARS = int(os.getenv("MAX_LLM_INPUT_CHARS", "6000"))

if "SECRET_KEY" not in os.environ:
    logger.warning("SECRET_KEY not set in environment — using default value")
SECRET_KEY = os.getenv(
    "SECRET_KEY", "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4"
)

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters % and _ in user input."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def ensure_directories() -> None:
    os.makedirs(os.path.dirname(SQLITE_DB_PATH), exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)

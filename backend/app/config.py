"""
Application configuration.

All settings are read from environment variables with sensible defaults.
An optional .env file at the project root is loaded automatically.
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

# .env
_env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(os.path.abspath(_env_path), override=False)

logger = logging.getLogger(__name__)

# ============================================================
# Paths
# ============================================================
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)
_DATA_DIR = os.path.join(_PROJECT_DIR, "data")

SQLITE_DB_PATH = os.path.join(_DATA_DIR, "library.db")
CHROMA_PERSIST_DIR = os.path.join(_DATA_DIR, "chroma_db")
CHECKPOINT_DB_PATH = os.path.join(_DATA_DIR, "checkpoints.db")
UPLOAD_DIR = os.path.join(_PROJECT_DIR, "uploads")

# ============================================================
# Server
# ============================================================
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")

# ============================================================
# Database
# ============================================================
#   SQLite:      sqlite+aiosqlite:///{SQLITE_DB_PATH}
#   PostgreSQL:  postgresql+asyncpg://user:pass@host:5432/dbname
#   MySQL:       mysql+aiomysql://user:pass@host:3306/dbname
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")

# ============================================================
# Checkpoint (LangGraph)
# ============================================================
CHECKPOINT_BACKEND = os.getenv("CHECKPOINT_BACKEND", "sqlite")


def _default_checkpoint_db_uri() -> str:
    """Derive a psycopg-compatible URI from DATABASE_URL or return a safe default."""
    url = DATABASE_URL
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    if url.startswith("postgres+asyncpg://"):
        return url.replace("postgres+asyncpg://", "postgresql://", 1)
    if url.startswith(("postgresql://", "postgres://")):
        return url
    return "postgresql://postgres:library123@localhost:5432/library"


CHECKPOINT_DB_URI = os.getenv("CHECKPOINT_DB_URI") or _default_checkpoint_db_uri()

# ============================================================
# Ollama — Chat & Embedding
# ============================================================
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.7"))

# ============================================================
# Reranker
# ============================================================
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://hf-mirror.com")

# ============================================================
# RAG
# ============================================================
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = 10
RAG_RERANK_TOP_K = 5

# ============================================================
# Document Processing — Unified Pipeline
# ============================================================
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MAX_INPUT_CHARS = int(os.getenv("DEEPSEEK_MAX_INPUT_CHARS", "100000"))
MAX_LLM_INPUT_CHARS = int(os.getenv("MAX_LLM_INPUT_CHARS", "6000"))
DOC_LARGE_THRESHOLD_CHARS = 60000  # documents above this need DeepSeek
VECTORIZATION_VERSION_CURRENT = 1

# ============================================================
# Book Data Source
# ============================================================
# "db"     — query local SQLite database (default)
# "online" — query OPAC catalog API via http://catalog.xujc.com
BOOK_DATA_SOURCE = os.getenv("BOOK_DATA_SOURCE", "db")
CATALOG_API_BASE = os.getenv("CATALOG_API_BASE", "http://catalog.xujc.com")

# ============================================================
# Online Search (SearXNG)
# ============================================================
SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")

# ============================================================
# Auth (JWT)
# ============================================================
if "SECRET_KEY" not in os.environ:
    logger.warning("SECRET_KEY not set in environment — using default value")
SECRET_KEY = os.getenv(
    "SECRET_KEY", "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4"
)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

# ============================================================
# CORS & Upload
# ============================================================
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173")
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50"))

# ============================================================
# Infrastructure
# ============================================================

# ============================================================
# Database Connection Pool
# ============================================================
DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "5"))
DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "10"))
DB_POOL_RECYCLE = int(os.getenv("DB_POOL_RECYCLE", "3600"))

# ============================================================
# Network Timeout
# ============================================================
SEARXNG_TIMEOUT = float(os.getenv("SEARXNG_TIMEOUT", "10.0"))
CATALOG_TIMEOUT = float(os.getenv("CATALOG_TIMEOUT", "15.0"))

# ============================================================
# LLM Processing Strategy
# ==========================================
LLM_RETRY_COUNT = int(os.getenv("LLM_RETRY_COUNT", "2"))


def ensure_directories() -> None:
    """Create data and upload directories if they don't exist."""
    os.makedirs(os.path.dirname(SQLITE_DB_PATH), exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)


# Re-export for backward compatibility — prefer importing from app.utils.sql directly.
from app.utils.sql import escape_like  # noqa: E402, F401

"""
Application configuration.

All settings are read from environment variables with sensible defaults.
An optional ``backend/.env`` file is loaded automatically (see ``backend/.env.example``).
"""

from __future__ import annotations

import ipaddress
import logging
import os
import secrets

from dotenv import load_dotenv


# .env  (note: lives in backend/, NOT the project root)
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(os.path.abspath(_ENV_PATH), override=False)

logger = logging.getLogger(__name__)


def _env_num(name: str, cast, default: str, *, minimum=None, maximum=None):
    """Read a numeric env var, naming the variable on failure.

    A bare ``int(os.getenv(...))`` raises e.g. ``invalid literal for int() with
    base 10: 'abc'`` with no hint about which variable was wrong. This also
    applies bounds, so values like ``MAX_UPLOAD_SIZE_MB=0`` or
    ``RAG_RERANK_MAX_CANDIDATES=-1`` fail at startup instead of silently
    changing behaviour.
    """
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        raw = default
    try:
        value = cast(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{name}={raw!r} is not a valid {cast.__name__} (expected e.g. {default!r})"
        ) from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name}={value} is below the minimum of {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name}={value} is above the maximum of {maximum}")
    return value


def _env_str(name: str, default: str, *, allowed: tuple[str, ...] | None = None) -> str:
    """Read a string env var, optionally enforcing an allowed set."""
    value = os.getenv(name, default).strip().lower()
    if allowed is not None and value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, got {value!r}")
    return value


# ============================================================
# Paths
# ============================================================
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)  # backend/
_DATA_DIR = os.path.join(_PROJECT_DIR, "data")

SQLITE_DB_PATH = os.path.join(_DATA_DIR, "library.db")
CHROMA_PERSIST_DIR = os.path.join(_DATA_DIR, "chroma_db")
CHECKPOINT_DB_PATH = os.path.join(_DATA_DIR, "checkpoints.db")
UPLOAD_DIR = os.path.join(_PROJECT_DIR, "uploads")
_SECRET_KEY_FILE = os.path.join(_DATA_DIR, ".secret_key")

# ============================================================
# Server
# ============================================================
HOST = os.getenv("HOST", "127.0.0.1")
PORT = _env_num("PORT", int, "8000", minimum=1, maximum=65535)
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")
# Only trust forwarding headers from explicitly configured reverse proxies.
# A comma-separated list may contain IP addresses or CIDRs; empty means direct
# peer addresses are used, which is the safe default.
TRUSTED_PROXY_IPS = os.getenv("TRUSTED_PROXY_IPS", "").strip()
try:
    TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value.strip(), strict=False)
        for value in TRUSTED_PROXY_IPS.split(",")
        if value.strip()
    )
except ValueError as exc:
    raise ValueError("TRUSTED_PROXY_IPS must contain valid IP addresses or CIDRs") from exc

# ============================================================
# Database — SQLite only
# ============================================================
# This project is SQLite-only. Postgres/MySQL support (and the coupling that came
# with it) was removed deliberately; see backend/README.md.
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")


def sqlite_file_path() -> str:
    """`DATABASE_URL` 实际指向的那个 SQLite 文件。

    **数据脚本必须用它，不要拼 `data/library.db`。**

    脚本容易出现「写库走 `DATABASE_URL`、读参考数据走硬编码路径」的错配：
    `seed_demo.py` 曾经从硬编码的 `data/library.db` 取真实书籍池，
    再把借阅记录写进 `DATABASE_URL` 指向的库。两者不同时要么外键失败，
    要么更糟 —— 凑巧存在同名 id，于是静默生成指向错误书籍的记录。
    """
    if DATABASE_URL.startswith("sqlite"):
        _, _, tail = DATABASE_URL.partition(":///")
        if tail:
            return tail
    return SQLITE_DB_PATH


# ============================================================
# LLM provider selection
# ============================================================
# "deepseek" — DeepSeek online API (default; requires DEEPSEEK_API_KEY)
# "ollama"   — local Ollama (offline development / fallback)
LLM_PROVIDER = _env_str("LLM_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

# Ollama — used as the chat provider when LLM_PROVIDER=ollama, and as the
# embedding backend in all modes.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")

# Chat model name. Interpreted as an Ollama tag when LLM_PROVIDER=ollama.
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
LLM_TEMPERATURE = _env_num("LLM_TEMPERATURE", float, "0.7", minimum=0.0, maximum=2.0)

# ============================================================
# DeepSeek
# ============================================================
# Model id. NOTE: `deepseek-v4-flash` is a RETIRED alias that DeepSeek still
# accepts but serves via DeepSeek-V4.1-Flash. `deepseek-flash` is the current id.
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

# Thinking mode. DeepSeek defaults to enabled (effort=high), but when a request
# carries `tools` the API REQUIRES `reasoning_content` to be round-tripped on
# every subsequent turn or it returns HTTP 400. This agent always sends tools,
# so thinking is disabled by default: it avoids that whole failure class, cuts
# time-to-first-token, and reduces cost. Note that `temperature` is ignored
# while thinking is enabled.
# Set DEEPSEEK_THINKING=enabled to opt back in.
DEEPSEEK_THINKING = _env_str("DEEPSEEK_THINKING", "disabled", allowed=("enabled", "disabled"))

DEEPSEEK_MAX_INPUT_CHARS = _env_num("DEEPSEEK_MAX_INPUT_CHARS", int, "100000", minimum=1000)
MAX_LLM_INPUT_CHARS = _env_num("MAX_LLM_INPUT_CHARS", int, "6000", minimum=500)

# ============================================================
# Document processing — unified pipeline
# ============================================================
# Which provider refines/parses uploaded documents. Admin-only, one-shot
# operation, so the bounded cost of DeepSeek is usually worth the quality and
# the much larger context window. Set REFINE_PROVIDER=ollama to use the local
# model instead.
REFINE_PROVIDER = _env_str("REFINE_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

DOC_LARGE_THRESHOLD_CHARS = 60000  # documents above this exceed the local model
VECTORIZATION_VERSION_CURRENT = 1

# ============================================================
# Reranker (local)
# ============================================================
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")

# HuggingFace download settings.
#
# HF_ENDPOINT defaults to EMPTY, i.e. the real huggingface.co. The previous
# default (https://hf-mirror.com) is broken with current huggingface_hub: the
# mirror redirects to a Xet CDN whose response fails the client's metadata
# validation, so every download dies with "Distant resource does not seem to be
# on huggingface.co". Set it explicitly only if huggingface.co is unreachable
# AND the mirror works for your client version.
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "").strip()

# Where downloaded models are cached. Defaults inside data/ rather than the
# global ~/.cache/huggingface, which on some Windows setups is not writable by
# the application account (WinError 5). data/ is gitignored — exclude
# data/hf_cache from backups (it is ~2 GB) and delete it to force a re-download.
HF_HOME = os.getenv("HF_HOME", os.path.join(_DATA_DIR, "hf_cache"))

# Publish them into the process environment **here**, at the top of the import
# graph, because `huggingface_hub` reads HF_HOME once at *its* import time and
# freezes the result into `constants.HF_HUB_CACHE`. Setting the variable later has
# no effect at all.
#
# This was a real, silent failure: it used to be set in `reranker_service`, but
# `import app.main` pulls `huggingface_hub` in during its own module-level imports,
# which run *before* the lifespan imports `reranker_service`. So HF_HUB_CACHE had
# already frozen to the unwritable ~/.cache/huggingface, the reranker failed with
# WinError 5, and RAG silently degraded to plain score ordering.
#
# Assign rather than setdefault: `HF_HOME` above already reflects any operator-set
# value, so this is a no-op in that case, while it removes the footgun of a stale
# external value silently winning.
os.environ["HF_HOME"] = HF_HOME
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT

# The reranker loads from disk/HuggingFace. Two bounds keep a cold, slow or broken
# download from ever stalling a user request:
#   RERANKER_WAIT_SECONDS   — how long a retrieval may wait for a load in flight
#   RERANKER_RETRY_COOLDOWN — minimum gap between load attempts, so a failing
#                             download is retried occasionally, not per request
# While the model is not ready, reranking degrades to simple score ordering.
RERANKER_WAIT_SECONDS = _env_num("RERANKER_WAIT_SECONDS", float, "10.0", minimum=0.0)
RERANKER_RETRY_COOLDOWN = _env_num("RERANKER_RETRY_COOLDOWN", float, "300.0", minimum=0.0)

# ============================================================
# RAG
# ============================================================
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = _env_num("RAG_TOP_K", int, "10", minimum=1, maximum=100)
RAG_RERANK_TOP_K = _env_num("RAG_RERANK_TOP_K", int, "5", minimum=1, maximum=100)

# Cross-encoder reranking is by far the slowest part of retrieval: measured at
# ~1.6s per candidate on CPU, so 20 candidates cost ~32s while the embedding and
# ChromaDB lookups together cost ~0.3s. RAG_RERANK_MAX_CANDIDATES bounds that by
# capping how many candidates reach the cross-encoder (the collections are
# interleaved first, so each is still represented).
#
#   RAG_RERANK_ENABLED=0        -> skip reranking entirely (retrieval ~0.3s)
#   RAG_RERANK_MAX_CANDIDATES=8 -> ~13s on CPU
#   RAG_RERANK_MAX_CANDIDATES=4 -> ~6s on CPU
#
# Lower values trade a little retrieval precision for much better latency.
RAG_RERANK_ENABLED = os.getenv("RAG_RERANK_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
RAG_RERANK_MAX_CANDIDATES = _env_num("RAG_RERANK_MAX_CANDIDATES", int, "8", minimum=1, maximum=200)

# ============================================================
# Book data source
# ============================================================
# "db"     — query the local SQLite database (default)
# "online" — query an OPAC catalog API
BOOK_DATA_SOURCE = _env_str("BOOK_DATA_SOURCE", "db", allowed=("db", "online"))
CATALOG_API_BASE = os.getenv("CATALOG_API_BASE", "http://catalog.xujc.com")
CATALOG_TIMEOUT = _env_num("CATALOG_TIMEOUT", float, "15.0", minimum=1.0)

# ============================================================
# Online search
# ============================================================
# Plug-in search backends; no container required.
#   "bocha"   — Bocha Web Search API (default; needs BOCHA_API_KEY)
#   "baidu"   — Baidu Qianfan search (free daily quota; needs BAIDU_API_KEY/SECRET)
#   "searxng" — self/remote-hosted SearXNG (needs SEARXNG_BASE_URL)
#   "none"    — disable the online-search tool
SEARCH_PROVIDER = _env_str(
    "SEARCH_PROVIDER", "bocha", allowed=("bocha", "baidu", "searxng", "none", "off", "disabled")
)
SEARCH_TIMEOUT = _env_num("SEARCH_TIMEOUT", float, "10.0", minimum=1.0)

BOCHA_API_KEY = os.getenv("BOCHA_API_KEY", "").strip()
BOCHA_BASE_URL = os.getenv("BOCHA_BASE_URL", "https://api.bochaai.com")

# Qianfan v2 AI Search authenticates with a single bearer API key.
BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "").strip()
BAIDU_SEARCH_URL = os.getenv("BAIDU_SEARCH_URL", "https://qianfan.baidubce.com/v2/ai_search/web_search")

SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")

# --- 微信公众号同步（活动中心）-----------------------------------------
#   "api"  — 微信官方 API，需已认证服务号 + WECHAT_APPID / WECHAT_SECRET
#   "none" — 默认。自动同步关闭，但活动中心的「批量导入链接」照样可用（零凭据）
#
# 默认取 none 而不是 api：没有凭据时选 api 只会得到一条必然失败的路径，
# 而 none 会给出可操作的提示（去配凭据，或用批量粘贴）。
WECHAT_SYNC_PROVIDER = _env_str("WECHAT_SYNC_PROVIDER", "none", allowed=("api", "none", "off", "disabled"))
WECHAT_APPID = os.getenv("WECHAT_APPID", "").strip()
WECHAT_SECRET = os.getenv("WECHAT_SECRET", "").strip()

# ============================================================
# Auth (JWT)
# ============================================================
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

# Secrets that must never be used to sign tokens. These values were committed to
# this repository's git history (docker-compose.yml, backend/.env.example), so
# anyone with the source can forge a JWT for any account — including admin.
# They are rejected loudly instead of being silently honoured.
_COMPROMISED_SECRET_KEYS = frozenset(
    {
        "fcf325936ba24b0c976e21a44bc731758678dc7ca4a3cbe11cbf0b03925cac74",
        "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4",
    }
)
_MIN_SECRET_KEY_BYTES = 32


def _validate_secret_key(key: str) -> str:
    """Reject keys that are compromised, too weak, or obvious placeholders."""
    if key in _COMPROMISED_SECRET_KEYS:
        raise RuntimeError(
            "SECRET_KEY is a value that was committed to this repository's git "
            "history and is therefore public. Anyone could forge a valid JWT for "
            "any account, including admin.\n"
            "  Generate a new one:\n"
            '      python -c "import secrets; print(secrets.token_hex(32))"\n'
            "  Then set SECRET_KEY in backend/.env and restart."
        )
    if len(key.encode("utf-8")) < _MIN_SECRET_KEY_BYTES:
        raise RuntimeError(
            f"SECRET_KEY is too short ({len(key.encode('utf-8'))} bytes); "
            f"need at least {_MIN_SECRET_KEY_BYTES}.\n"
            '  Generate one: python -c "import secrets; print(secrets.token_hex(32))"'
        )
    return key


def _load_or_create_secret_key() -> str:
    """Return SECRET_KEY from the environment, else a persisted generated one.

    A hardcoded default would let anyone with the source forge valid JWTs, while
    a purely random per-process key would invalidate every session on restart.
    So generate once and persist to data/.secret_key (gitignored).
    """
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return _validate_secret_key(env_key)

    try:
        if os.path.exists(_SECRET_KEY_FILE):
            with open(_SECRET_KEY_FILE, encoding="utf-8") as fh:
                stored = fh.read().strip()
            # A previously persisted key may itself be compromised (e.g. copied
            # from the old .env.example), so validate on read too.
            if stored:
                return _validate_secret_key(stored)
            logger.warning("Ignoring empty SECRET_KEY file at %s", _SECRET_KEY_FILE)

        generated = secrets.token_hex(32)
        os.makedirs(_DATA_DIR, exist_ok=True)
        # O_EXCL so two processes starting together cannot both create the file
        # and then disagree about the key (which produced random 401s).
        try:
            fd = os.open(_SECRET_KEY_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            with open(_SECRET_KEY_FILE, encoding="utf-8") as fh:
                stored = fh.read().strip()
            if stored:
                return _validate_secret_key(stored)
            raise
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(generated)
        logger.warning(
            "SECRET_KEY env var not set — generated a new key at %s. "
            "Set SECRET_KEY explicitly in production.",
            _SECRET_KEY_FILE,
        )
        return generated
    except OSError as exc:  # pragma: no cover — filesystem-dependent
        logger.error(
            "Could not persist a generated SECRET_KEY (%s); using an ephemeral key. "
            "Sessions will not survive a restart until SECRET_KEY is set.",
            exc,
        )
        return secrets.token_hex(32)


SECRET_KEY = _load_or_create_secret_key()

# ============================================================
# CORS & upload
# ============================================================
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
MAX_UPLOAD_SIZE_MB = _env_num("MAX_UPLOAD_SIZE_MB", int, "50", minimum=1, maximum=2048)

# ============================================================
# LLM processing strategy
# ============================================================
LLM_RETRY_COUNT = _env_num("LLM_RETRY_COUNT", int, "2", minimum=0, maximum=10)


def ensure_directories() -> None:
    """Create data and upload directories if they don't exist."""
    os.makedirs(_DATA_DIR, exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)

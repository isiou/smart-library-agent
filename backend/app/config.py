"""应用配置加载、校验与数据路径定义"""

from __future__ import annotations

import ipaddress
import logging
import os
import secrets

from dotenv import load_dotenv


# 环境配置文件路径
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(os.path.abspath(_ENV_PATH), override=False)

logger = logging.getLogger(__name__)

_BOOL_TRUE = ("1", "true", "yes", "on")
_BOOL_FALSE = ("0", "false", "no", "off")


def _env_bool(name: str, default: bool = False) -> bool:
    """读取布尔型环境变量"""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in _BOOL_TRUE:
        return True
    if value in _BOOL_FALSE:
        return False
    return default


def _env_num(name: str, cast, default: str, *, minimum=None, maximum=None):
    """读取并校验数值型环境变量

    Args:
        name: 环境变量名
        cast: 目标数值类型转换函数
        default: 默认值字符串
        minimum: 最小允许值
        maximum: 最大允许值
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
    """读取并校验字符串型环境变量

    Args:
        name: 环境变量名
        default: 默认值
        allowed: 允许取值集合
    """
    value = os.getenv(name, default).strip().lower()
    if allowed is not None and value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, got {value!r}")
    return value


# 在线数据全局开关
ONLINE_DATA_MODE = _env_str("ONLINE_DATA_MODE", "off", allowed=("off", "on"))
ONLINE_DATA_ENABLED = ONLINE_DATA_MODE == "on"


# 数据与运行目录路径

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)
DATA_DIR = os.path.join(_PROJECT_DIR, "data")
# 分层数据子目录
_DB_DIR = os.path.join(DATA_DIR, "db")
_CHECKPOINT_DIR = os.path.join(DATA_DIR, "checkpoints")
_RUNTIME_DIR = os.path.join(DATA_DIR, "runtime")
SEED_DIR = os.path.join(DATA_DIR, "seed")

SQLITE_DB_PATH = os.path.join(_DB_DIR, "library.db")
# 对话附件存储目录
ATTACHMENT_STORAGE_DIR = os.getenv(
    "ATTACHMENT_STORAGE_DIR", os.path.join(DATA_DIR, "attachments")
)
# 网页图片缓存目录
WEB_IMAGE_CACHE_DIR = os.getenv(
    "WEB_IMAGE_CACHE_DIR", os.path.join(DATA_DIR, "web_images")
)
# ChromaDB 持久化目录
CHROMA_PERSIST_DIR = os.getenv(
    "CHROMA_PERSIST_DIR", os.path.join(DATA_DIR, "chroma_db")
)
# 会话检查点库与上传临时目录
CHECKPOINT_DB_PATH = os.getenv(
    "CHECKPOINT_DB_PATH", os.path.join(_CHECKPOINT_DIR, "checkpoints.db")
)
UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(_PROJECT_DIR, "uploads"))
# 后台任务快照文件路径
TASK_SNAPSHOT_PATH = os.getenv(
    "TASK_SNAPSHOT_PATH", os.path.join(_RUNTIME_DIR, "background_tasks.json")
)
_SECRET_KEY_FILE = os.path.join(_RUNTIME_DIR, ".secret_key")

# 服务端网络与部署配置
HOST = os.getenv("HOST", "127.0.0.1")
PORT = _env_num("PORT", int, "8000", minimum=1, maximum=65535)
RELOAD = _env_bool("RELOAD", False)
# 非本机绑定放行开关
ALLOW_INSECURE_DEPLOYMENT = _env_bool("ALLOW_INSECURE_DEPLOYMENT", False)
# OpenAPI 与 Swagger 文档开关
ENABLE_API_DOCS = _env_bool("ENABLE_API_DOCS", False)
# 受信反向代理 IP 或 CIDR 列表
TRUSTED_PROXY_IPS = os.getenv("TRUSTED_PROXY_IPS", "").strip()
try:
    TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value.strip(), strict=False)
        for value in TRUSTED_PROXY_IPS.split(",")
        if value.strip()
    )
except ValueError as exc:
    raise ValueError(
        "TRUSTED_PROXY_IPS must contain valid IP addresses or CIDRs"
    ) from exc

# SQLite 数据库配置

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")


def sqlite_file_path() -> str:
    """解析 `DATABASE_URL` 对应的 SQLite 文件路径"""
    if DATABASE_URL.startswith("sqlite"):
        _, _, tail = DATABASE_URL.partition(":///")
        if tail:
            return tail
    return SQLITE_DB_PATH


# 对话与嵌入模型配置

# 对话模型提供方
LLM_PROVIDER = _env_str("LLM_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

# Ollama 服务地址与嵌入超时策略
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
# 嵌入请求超时上限（秒）
EMBEDDING_TIMEOUT_SECONDS = _env_num(
    "EMBEDDING_TIMEOUT_SECONDS", int, "120", minimum=1, maximum=600
)
# 嵌入模型驻留时间（秒，-1 表示常驻）
EMBEDDING_KEEP_ALIVE_SECONDS = _env_num(
    "EMBEDDING_KEEP_ALIVE_SECONDS", int, "1800", minimum=-1, maximum=86400
)

# Ollama 对话模型名称与采样温度
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen3.5:4b")
LLM_TEMPERATURE = _env_num("LLM_TEMPERATURE", float, "0.7", minimum=0.0, maximum=2.0)

# DeepSeek 在线模型配置

DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

# 深度思考模式与推理强度
DEEPSEEK_THINKING = _env_str(
    "DEEPSEEK_THINKING", "enabled", allowed=("enabled", "disabled")
)
DEEPSEEK_REASONING_EFFORT = _env_str(
    "DEEPSEEK_REASONING_EFFORT", "high", allowed=("low", "high", "max")
)

# 联网工具模式（api 为客户端直连，server 为 DeepSeek 服务端执行）
_configured_web_mode = _env_str(
    "DEEPSEEK_WEB_SEARCH_MODE", "api", allowed=("api", "server")
)
if _configured_web_mode == "server" and LLM_PROVIDER != "deepseek":
    logger.warning(
        "DEEPSEEK_WEB_SEARCH_MODE=server 需要 LLM_PROVIDER=deepseek，已回退 api（当前 %s）",
        LLM_PROVIDER,
    )
    _configured_web_mode = "api"
DEEPSEEK_WEB_SEARCH_MODE = _configured_web_mode
DEEPSEEK_SERVER_WEB_TOOLS = ONLINE_DATA_ENABLED and _configured_web_mode == "server"
if _configured_web_mode == "server" and not DEEPSEEK_SERVER_WEB_TOOLS:
    logger.warning(
        "ONLINE_DATA_MODE=off：DEEPSEEK_WEB_SEARCH_MODE=server 不生效，联网工具保持关闭"
    )

# 内容安全审核级别
DEEPSEEK_SAFETY_CHECK = _env_str(
    "DEEPSEEK_SAFETY_CHECK", "off", allowed=("off", "low", "high")
)

# 单轮最大输出 token 数（0 表示使用服务端默认值）
DEEPSEEK_MAX_OUTPUT_TOKENS = _env_num(
    "DEEPSEEK_MAX_OUTPUT_TOKENS", int, "0", minimum=0, maximum=384000
)

DEEPSEEK_MAX_INPUT_CHARS = _env_num(
    "DEEPSEEK_MAX_INPUT_CHARS", int, "100000", minimum=1000
)

# 语音合成与识别引擎配置
SPEECH_PROVIDER = _env_str(
    "SPEECH_PROVIDER", "auto", allowed=("auto", "deepseek", "browser")
)
DEEPSEEK_TTS_VOICE = _env_str(
    "DEEPSEEK_TTS_VOICE", "stella", allowed=("stella", "tide")
)
SPEECH_LIMIT = _env_num("SPEECH_LIMIT", int, "30", minimum=1, maximum=1000)
if SPEECH_PROVIDER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("SPEECH_PROVIDER=deepseek 但缺少 DEEPSEEK_API_KEY，语音功能不可用")

# 附件解析模式（仅 deepseek 对话模式支持 input_file）
ATTACHMENT_PARSER = _env_str(
    "ATTACHMENT_PARSER", "local", allowed=("local", "deepseek")
)
if ATTACHMENT_PARSER == "deepseek" and LLM_PROVIDER != "deepseek":
    logger.warning(
        "ATTACHMENT_PARSER=deepseek 需要 LLM_PROVIDER=deepseek，已回退 local（当前 %s）",
        LLM_PROVIDER,
    )
    ATTACHMENT_PARSER = "local"
DEEPSEEK_FILE_PURPOSE = _env_str(
    "DEEPSEEK_FILE_PURPOSE",
    "text_recognition",
    allowed=("text_recognition", "rich_layout_recognition"),
)
# 知识库 PDF 识别提供方
KNOWLEDGE_OCR_PROVIDER = _env_str(
    "KNOWLEDGE_OCR_PROVIDER", "local", allowed=("local", "deepseek")
)
if ATTACHMENT_PARSER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning(
        "ATTACHMENT_PARSER=deepseek 但缺少 DEEPSEEK_API_KEY，附件按本地解析运行"
    )
if KNOWLEDGE_OCR_PROVIDER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning(
        "KNOWLEDGE_OCR_PROVIDER=deepseek 但缺少 DEEPSEEK_API_KEY，PDF 导入按本地识别运行"
    )

OLLAMA_MAX_INPUT_CHARS = _env_num("OLLAMA_MAX_INPUT_CHARS", int, "6000", minimum=500)
# 历史对话消息字符预算
MAX_HISTORY_CHARS = _env_num("MAX_HISTORY_CHARS", int, "24000", minimum=1000)

# 单轮附件大小与数量上限
MAX_ATTACHMENT_BYTES = _env_num(
    "MAX_ATTACHMENT_BYTES",
    int,
    str(10 * 1024 * 1024),
    minimum=1024,
    maximum=64 * 1024 * 1024,
)
MAX_ATTACHMENT_TOTAL_BYTES = _env_num(
    "MAX_ATTACHMENT_TOTAL_BYTES",
    int,
    str(30 * 1024 * 1024),
    minimum=1024,
    maximum=64 * 1024 * 1024,
)
MAX_ATTACHMENTS_PER_MESSAGE = _env_num(
    "MAX_ATTACHMENTS_PER_MESSAGE", int, "4", minimum=1, maximum=8
)

# 文档解析与向量化配置

# 文档整理模型提供方
REFINE_PROVIDER = _env_str(
    "REFINE_PROVIDER", "deepseek", allowed=("deepseek", "ollama")
)

# 本地模型文档字符上限
DOC_LARGE_THRESHOLD_CHARS = _env_num(
    "DOC_LARGE_THRESHOLD_CHARS", int, "60000", minimum=1000, maximum=1000000
)

# 知识库向量化方案版本（0 为分块向量，1 为单向量）
VECTORIZATION_VERSION_CURRENT = 1

# 本地重排模型配置

RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
# 重排推理设备（auto 优先使用 CUDA）
RERANKER_DEVICE = _env_str("RERANKER_DEVICE", "auto", allowed=("auto", "cpu", "cuda"))

# HuggingFace 镜像端点配置
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
_HF_ENDPOINT_OFF = {"off", "none", "false", "0", "no"}


def resolve_hf_endpoint(raw: str | None) -> str:
    """解析 `HF_ENDPOINT` 配置，返回空串表示直连官方站点

    Args:
        raw: 环境变量原始值
    """
    value = (raw or "").strip()
    if not value:
        return DEFAULT_HF_ENDPOINT
    if value.lower() in _HF_ENDPOINT_OFF:
        return ""
    return value


HF_ENDPOINT = resolve_hf_endpoint(os.getenv("HF_ENDPOINT"))

# 模型本地缓存目录
HF_HOME = os.getenv("HF_HOME", os.path.join(DATA_DIR, "hf_cache"))

# 在导入 huggingface_hub 前注入环境变量
os.environ["HF_HOME"] = HF_HOME
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT
else:
    # 显式移除 off 标志避免被视为请求地址
    os.environ.pop("HF_ENDPOINT", None)

# 重排模型加载等待时间与失败冷却间隔（秒）
RERANKER_WAIT_SECONDS = _env_num("RERANKER_WAIT_SECONDS", float, "10.0", minimum=0.0)
RERANKER_RETRY_COOLDOWN_SECONDS = _env_num(
    "RERANKER_RETRY_COOLDOWN_SECONDS", float, "300.0", minimum=0.0
)

# RAG 分块与检索配置

DEFAULT_CHUNK_SIZE = _env_num(
    "DEFAULT_CHUNK_SIZE", int, "500", minimum=100, maximum=4000
)
DEFAULT_CHUNK_OVERLAP = _env_num(
    "DEFAULT_CHUNK_OVERLAP", int, "100", minimum=0, maximum=1000
)
# 启动阶段校验分块参数关系
if DEFAULT_CHUNK_OVERLAP >= DEFAULT_CHUNK_SIZE:
    raise ValueError(
        f"DEFAULT_CHUNK_OVERLAP ({DEFAULT_CHUNK_OVERLAP}) must be < DEFAULT_CHUNK_SIZE ({DEFAULT_CHUNK_SIZE})"
    )
RAG_TOP_K = _env_num("RAG_TOP_K", int, "10", minimum=1, maximum=100)
RAG_RERANK_TOP_K = _env_num("RAG_RERANK_TOP_K", int, "5", minimum=1, maximum=100)

# 交叉编码器重排开关与候选数上限
RAG_RERANK_ENABLED = _env_bool("RAG_RERANK_ENABLED", True)
RAG_RERANK_MAX_CANDIDATES = _env_num(
    "RAG_RERANK_MAX_CANDIDATES", int, "8", minimum=1, maximum=200
)

# 馆藏书目数据源配置

# 书目数据源（ONLINE_DATA_MODE=off 时强制使用 db）
_configured_book_source = _env_str(
    "BOOK_DATA_SOURCE",
    "online" if ONLINE_DATA_ENABLED else "db",
    allowed=("db", "online"),
)
if not ONLINE_DATA_ENABLED and _configured_book_source != "db":
    logger.warning(
        "ONLINE_DATA_MODE=off：忽略 BOOK_DATA_SOURCE=%s，使用本地 db",
        _configured_book_source,
    )
BOOK_DATA_SOURCE = _configured_book_source if ONLINE_DATA_ENABLED else "db"
OPAC_BASE_URL = os.getenv("OPAC_BASE_URL", "http://catalog.xujc.com")
OPAC_TIMEOUT_SECONDS = _env_num("OPAC_TIMEOUT_SECONDS", float, "15.0", minimum=1.0)
# 馆藏全文检索 FTS5 开关
BOOK_SEARCH_FTS_ENABLED = _env_bool("BOOK_SEARCH_FTS_ENABLED", True)

# 官网热门书单同步配置
CATALOG_HIGHLIGHTS_SYNC_ENABLED = ONLINE_DATA_ENABLED and _env_bool(
    "CATALOG_HIGHLIGHTS_SYNC_ENABLED", True
)
CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS = _env_num(
    "CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS", float, "6.0", minimum=0.5
)

# 联网搜索提供方配置
_configured_search_provider = _env_str(
    "SEARCH_PROVIDER",
    "bocha",
    allowed=("bocha", "baidu", "searxng", "deepseek", "none", "off", "disabled"),
)
if not ONLINE_DATA_ENABLED and _configured_search_provider not in {
    "none",
    "off",
    "disabled",
}:
    logger.warning(
        "ONLINE_DATA_MODE=off：忽略 SEARCH_PROVIDER=%s，联网搜索已关闭",
        _configured_search_provider,
    )
SEARCH_PROVIDER = _configured_search_provider if ONLINE_DATA_ENABLED else "none"
SEARCH_TIMEOUT_SECONDS = _env_num("SEARCH_TIMEOUT_SECONDS", float, "10.0", minimum=1.0)

BOCHA_API_KEY = os.getenv("BOCHA_API_KEY", "").strip()
BOCHA_BASE_URL = os.getenv("BOCHA_BASE_URL", "https://api.bochaai.com")

# 百度千帆搜索认证密钥与接口地址
BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "").strip()
BAIDU_SEARCH_URL = os.getenv(
    "BAIDU_SEARCH_URL", "https://qianfan.baidubce.com/v2/ai_search/web_search"
)

SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")

# DeepSeek 联网搜索与网页抓取配置
DEEPSEEK_SEARCH_API_KEY = (
    os.getenv("DEEPSEEK_SEARCH_API_KEY", "").strip() or DEEPSEEK_API_KEY
)
DEEPSEEK_SEARCH_BASE_URL = (
    os.getenv("DEEPSEEK_SEARCH_BASE_URL", "").strip() or DEEPSEEK_BASE_URL
)
DEEPSEEK_SEARCH_BASE_URL = DEEPSEEK_SEARCH_BASE_URL.rstrip("/")
# 搜索结果正文摘要开关
DEEPSEEK_SEARCH_NEED_CONTENT = _env_bool("DEEPSEEK_SEARCH_NEED_CONTENT", False)
# 单条搜索结果正文截取上限
DEEPSEEK_SEARCH_CONTENT_MAX_CHARS = _env_num(
    "DEEPSEEK_SEARCH_CONTENT_MAX_CHARS", int, "1200", minimum=200, maximum=8000
)

# DeepSeek Fetch 网页抓取配置
DEEPSEEK_FETCH_ENABLED = ONLINE_DATA_ENABLED and _env_bool(
    "DEEPSEEK_FETCH_ENABLED", True
)
DEEPSEEK_FETCH_TIMEOUT_SECONDS = _env_num(
    "DEEPSEEK_FETCH_TIMEOUT_SECONDS", float, "20.0", minimum=1.0
)
DEEPSEEK_FETCH_MAX_CHARS = _env_num(
    "DEEPSEEK_FETCH_MAX_CHARS", int, "6000", minimum=500, maximum=50000
)

# 微信公众号同步配置
_configured_wechat_provider = _env_str(
    "WECHAT_SYNC_PROVIDER", "none", allowed=("api", "none", "off", "disabled")
)
if not ONLINE_DATA_ENABLED and _configured_wechat_provider not in {
    "none",
    "off",
    "disabled",
}:
    logger.warning(
        "ONLINE_DATA_MODE=off：忽略 WECHAT_SYNC_PROVIDER=%s，自动同步已关闭",
        _configured_wechat_provider,
    )
WECHAT_SYNC_PROVIDER = _configured_wechat_provider if ONLINE_DATA_ENABLED else "none"
WECHAT_APP_ID = os.getenv("WECHAT_APP_ID", "").strip()
WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET", "").strip()

# JWT 认证配置
ALGORITHM = "HS256"
# 访问令牌有效期（7 天）
ACCESS_TOKEN_EXPIRE_MINUTES = _env_num(
    "ACCESS_TOKEN_EXPIRE_MINUTES", int, str(60 * 24 * 7), minimum=1, maximum=43200
)

# 已公开泄露的禁用密钥集合
_COMPROMISED_SECRET_KEYS = frozenset(
    {
        "fcf325936ba24b0c976e21a44bc731758678dc7ca4a3cbe11cbf0b03925cac74",
        "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4",
    }
)
_MIN_SECRET_KEY_BYTES = 32


def _validate_secret_key(key: str) -> str:
    """校验 JWT 密钥安全性与最小字节长度"""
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
    """加载或生成并持久化 JWT 签名密钥"""
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return _validate_secret_key(env_key)

    try:
        if os.path.exists(_SECRET_KEY_FILE):
            with open(_SECRET_KEY_FILE, encoding="utf-8") as fh:
                stored = fh.read().strip()
            # 校验持久化密钥合法性
            if stored:
                return _validate_secret_key(stored)
            logger.warning("忽略空的 SECRET_KEY 文件 %s", _SECRET_KEY_FILE)

        generated = secrets.token_hex(32)
        os.makedirs(_RUNTIME_DIR, exist_ok=True)
        # 使用 O_EXCL 原子创建密钥文件防止并发竞争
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
            "未设置 SECRET_KEY 环境变量，已生成新密钥 %s；生产环境须显式配置"
            "Set SECRET_KEY explicitly in production.",
            _SECRET_KEY_FILE,
        )
        return generated
    except OSError as exc:  # pragma: no cover
        logger.error(
            "生成的 SECRET_KEY 无法持久化（%s），改用临时密钥；未配置 SECRET_KEY 前会话无法跨重启保留"
            "Sessions will not survive a restart until SECRET_KEY is set.",
            exc,
        )
        return secrets.token_hex(32)


SECRET_KEY = _load_or_create_secret_key()

# CORS 与文件上传限制

CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
MAX_UPLOAD_SIZE_MB = _env_num("MAX_UPLOAD_SIZE_MB", int, "50", minimum=1, maximum=2048)

# 官网最新消息同步配置

LATEST_NEWS_SYNC_ENABLED = ONLINE_DATA_ENABLED and _env_bool(
    "LATEST_NEWS_SYNC_ENABLED", True
)
LATEST_NEWS_SYNC_INTERVAL_HOURS = _env_num(
    "LATEST_NEWS_SYNC_INTERVAL_HOURS", float, "1.0", minimum=1.0
)

# 官网服务指南、规章与阅读活动同步配置
OFFICIAL_CONTENT_SYNC_ENABLED = ONLINE_DATA_ENABLED and _env_bool(
    "OFFICIAL_CONTENT_SYNC_ENABLED", True
)
OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS = _env_num(
    "OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS", float, "24.0", minimum=1.0
)
OFFICIAL_CONTENT_MONTHS = _env_num(
    "OFFICIAL_CONTENT_MONTHS", int, "24", minimum=1, maximum=120
)

# LLM 调用重试与超时配置
LLM_RETRY_COUNT = _env_num("LLM_RETRY_COUNT", int, "2", minimum=0, maximum=10)
# 单次 HTTP 连接与读取超时（秒）
LLM_CONNECT_TIMEOUT_SECONDS = _env_num(
    "LLM_CONNECT_TIMEOUT_SECONDS", float, "10.0", minimum=1.0, maximum=120.0
)
LLM_READ_TIMEOUT_SECONDS = _env_num(
    "LLM_READ_TIMEOUT_SECONDS", float, "180.0", minimum=1.0, maximum=1800.0
)
# 单次 LLM 调用总超时预算（秒）
LLM_TOTAL_TIMEOUT_SECONDS = _env_num(
    "LLM_TOTAL_TIMEOUT_SECONDS", float, "240.0", minimum=0.0, maximum=7200.0
)
# LLM 专用线程池大小
LLM_EXECUTOR_THREADS = _env_num("LLM_EXECUTOR_THREADS", int, "4", minimum=1, maximum=16)


def ensure_directories() -> None:
    """初始化必需的数据目录与上传目录"""
    for directory in (
        DATA_DIR,
        _DB_DIR,
        _CHECKPOINT_DIR,
        _RUNTIME_DIR,
        SEED_DIR,
        CHROMA_PERSIST_DIR,
        UPLOAD_DIR,
        ATTACHMENT_STORAGE_DIR,
    ):
        os.makedirs(directory, exist_ok=True)

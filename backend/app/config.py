"""应用配置：从环境变量读取配置项并自动加载 `backend/.env`。"""

from __future__ import annotations

import ipaddress
import logging
import os
import secrets

from dotenv import load_dotenv


# .env 在 backend/ 下，不在项目根目录
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(os.path.abspath(_ENV_PATH), override=False)

logger = logging.getLogger(__name__)


def _env_num(name: str, cast, default: str, *, minimum=None, maximum=None):
    """读取数值型环境变量并校验上下界，出错时报出变量名。"""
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
    """读取字符串型环境变量，可限定取值集合。"""
    value = os.getenv(name, default).strip().lower()
    if allowed is not None and value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, got {value!r}")
    return value


# 在线数据总开关，优先于 BOOK_DATA_SOURCE、各类 SYNC_ENABLED 与 SEARCH_PROVIDER。
ONLINE_DATA_MODE = _env_str("ONLINE_DATA_MODE", "off", allowed=("off", "on"))
ONLINE_DATA_ENABLED = ONLINE_DATA_MODE == "on"


# 路径

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)  # backend/ 目录
DATA_DIR = os.path.join(_PROJECT_DIR, "data")
# 数据目录按用途分层：主库、检查点、运行期状态、演示语料各自独立，
# 不再把 .db / .json / 密钥散落在 data/ 根下。
_DB_DIR = os.path.join(DATA_DIR, "db")
_CHECKPOINT_DIR = os.path.join(DATA_DIR, "checkpoints")
_RUNTIME_DIR = os.path.join(DATA_DIR, "runtime")
SEED_DIR = os.path.join(DATA_DIR, "seed")

SQLITE_DB_PATH = os.path.join(_DB_DIR, "library.db")
# 上传原文件的本地副本目录。后续接 OSS 时只替换存储实现，元数据仍落数据库。
ATTACHMENT_STORAGE_DIR = os.getenv("ATTACHMENT_STORAGE_DIR", os.path.join(DATA_DIR, "attachments"))
# 网页图片缓存：按内容哈希存放，由同源端点读取；可覆盖以适配测试或迁移。
WEB_IMAGE_CACHE_DIR = os.getenv("WEB_IMAGE_CACHE_DIR", os.path.join(DATA_DIR, "web_images"))
# 可覆盖，便于测试与 CI 指向临时目录。
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", os.path.join(DATA_DIR, "chroma_db"))
# checkpoint 与上传目录同样可覆盖：测试进程必须指向 `data/.pytest/p<pid>/`。
CHECKPOINT_DB_PATH = os.getenv("CHECKPOINT_DB_PATH", os.path.join(_CHECKPOINT_DIR, "checkpoints.db"))
UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(_PROJECT_DIR, "uploads"))
# 后台任务快照；与主库分离，测试可用独立路径避免并行写同一文件。
TASK_SNAPSHOT_PATH = os.getenv("TASK_SNAPSHOT_PATH", os.path.join(_RUNTIME_DIR, "background_tasks.json"))
_SECRET_KEY_FILE = os.path.join(_RUNTIME_DIR, ".secret_key")

# 服务端
HOST = os.getenv("HOST", "127.0.0.1")
PORT = _env_num("PORT", int, "8000", minimum=1, maximum=65535)
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")
# 默认口令与无 TLS 只允许本机/内网演示，绑定非 loopback 时必须显式放行。
ALLOW_INSECURE_DEPLOYMENT = os.getenv("ALLOW_INSECURE_DEPLOYMENT", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 生产默认关闭 API 文档；本地演示可显式打开。
ENABLE_API_DOCS = os.getenv("ENABLE_API_DOCS", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 只信任显式配置的反向代理（逗号分隔的 IP 或 CIDR）；留空表示忽略转发头，直连部署不要设它。
TRUSTED_PROXY_IPS = os.getenv("TRUSTED_PROXY_IPS", "").strip()
try:
    TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value.strip(), strict=False)
        for value in TRUSTED_PROXY_IPS.split(",")
        if value.strip()
    )
except ValueError as exc:
    raise ValueError("TRUSTED_PROXY_IPS must contain valid IP addresses or CIDRs") from exc

# 数据库（只支持 SQLite）

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")


def sqlite_file_path() -> str:
    """返回 `DATABASE_URL` 实际指向的 SQLite 文件，数据脚本统一经它取库路径。"""
    if DATABASE_URL.startswith("sqlite"):
        _, _, tail = DATABASE_URL.partition(":///")
        if tail:
            return tail
    return SQLITE_DB_PATH


# 对话 Provider 选择

# deepseek 为在线 API（默认，需 DEEPSEEK_API_KEY），ollama 为本地离线。
LLM_PROVIDER = _env_str("LLM_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

# Ollama 基址固定 127.0.0.1，避免 IPv6 解析回退延迟。
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
# 嵌入调用必须有时间上界，避免挂起的 Ollama 占满线程池拖住全部检索。
EMBEDDING_TIMEOUT_SECONDS = _env_num("EMBEDDING_TIMEOUT_SECONDS", int, "120", minimum=1, maximum=600)
# 保留嵌入模型避免空闲卸载后重载；-1 永久保留，0 沿用 Ollama 默认。
EMBEDDING_KEEP_ALIVE_SECONDS = _env_num(
    "EMBEDDING_KEEP_ALIVE_SECONDS", int, "1800", minimum=-1, maximum=86400
)

# 对话模型名。LLM_PROVIDER=ollama 时按 Ollama tag 解释。
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen3.5:4b")
LLM_TEMPERATURE = _env_num("LLM_TEMPERATURE", float, "0.7", minimum=0.0, maximum=2.0)

# DeepSeek（在线对话 API）

# 当前模型 id 是 `deepseek-flash`，不要写回旧别名 `deepseek-v4-flash`。
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

# 只控制是否开放深度思考开关；默认每条消息不思考，开启后的强度由 DEEPSEEK_REASONING_EFFORT 决定。
DEEPSEEK_THINKING = _env_str("DEEPSEEK_THINKING", "enabled", allowed=("enabled", "disabled"))
DEEPSEEK_REASONING_EFFORT = _env_str("DEEPSEEK_REASONING_EFFORT", "high", allowed=("low", "high", "max"))

# 联网工具实现方式：api = 客户端直连 Search/Fetch API；server = 由 DeepSeek 服务端执行。
# server 模式要求 LLM_PROVIDER=deepseek 且在线数据总开关已打开，否则回退 api。
_configured_web_mode = _env_str("DEEPSEEK_WEB_SEARCH_MODE", "api", allowed=("api", "server"))
if _configured_web_mode == "server" and LLM_PROVIDER != "deepseek":
    logger.warning(
        "DEEPSEEK_WEB_SEARCH_MODE=server 需要 LLM_PROVIDER=deepseek，已回退 api（当前 %s）",
        LLM_PROVIDER,
    )
    _configured_web_mode = "api"
DEEPSEEK_WEB_SEARCH_MODE = _configured_web_mode
DEEPSEEK_SERVER_WEB_TOOLS = ONLINE_DATA_ENABLED and _configured_web_mode == "server"
if _configured_web_mode == "server" and not DEEPSEEK_SERVER_WEB_TOOLS:
    logger.warning("ONLINE_DATA_MODE=off：DEEPSEEK_WEB_SEARCH_MODE=server 不生效，联网工具保持关闭")

# 内容安全审核：off 不开启；low 为 API 默认检查；high 开启基础风控（对外服务建议 high）。
DEEPSEEK_SAFETY_CHECK = _env_str("DEEPSEEK_SAFETY_CHECK", "off", allowed=("off", "low", "high"))

# 单轮输出上限（token）；0 表示不显式传参，由服务端默认值决定。
DEEPSEEK_MAX_OUTPUT_TOKENS = _env_num("DEEPSEEK_MAX_OUTPUT_TOKENS", int, "0", minimum=0, maximum=384000)

DEEPSEEK_MAX_INPUT_CHARS = _env_num("DEEPSEEK_MAX_INPUT_CHARS", int, "100000", minimum=1000)

# 语音双引擎：auto 有 Key 走 DeepSeek，否则浏览器 Web Speech；语音是对话模型能力，不受 ONLINE_DATA_MODE 闸门控制。
SPEECH_PROVIDER = _env_str("SPEECH_PROVIDER", "auto", allowed=("auto", "deepseek", "browser"))
DEEPSEEK_TTS_VOICE = _env_str("DEEPSEEK_TTS_VOICE", "stella", allowed=("stella", "tide"))
SPEECH_LIMIT = _env_num("SPEECH_LIMIT", int, "30", minimum=1, maximum=1000)
if SPEECH_PROVIDER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("SPEECH_PROVIDER=deepseek 但缺少 DEEPSEEK_API_KEY，语音功能不可用")

# 附件解析双轨：local 本地抽取（默认，离线可用）；deepseek 走 Files API 服务端解析（按页计费）。
# input_file 内容块只有 LLM_PROVIDER=deepseek 的对话模型能消费，其他 Provider 会每轮失败，直接回退 local。
ATTACHMENT_PARSER = _env_str("ATTACHMENT_PARSER", "local", allowed=("local", "deepseek"))
if ATTACHMENT_PARSER == "deepseek" and LLM_PROVIDER != "deepseek":
    logger.warning(
        "ATTACHMENT_PARSER=deepseek 需要 LLM_PROVIDER=deepseek，已回退 local（当前 %s）",
        LLM_PROVIDER,
    )
    ATTACHMENT_PARSER = "local"
DEEPSEEK_FILE_PURPOSE = _env_str(
    "DEEPSEEK_FILE_PURPOSE", "text_recognition", allowed=("text_recognition", "rich_layout_recognition")
)
# 知识库 PDF 导入的识别引擎：local 用 pypdf；deepseek 用 OCR API（按页计费，失败回退 pypdf）。
KNOWLEDGE_OCR_PROVIDER = _env_str("KNOWLEDGE_OCR_PROVIDER", "local", allowed=("local", "deepseek"))
if ATTACHMENT_PARSER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("ATTACHMENT_PARSER=deepseek 但缺少 DEEPSEEK_API_KEY，附件按本地解析运行")
if KNOWLEDGE_OCR_PROVIDER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("KNOWLEDGE_OCR_PROVIDER=deepseek 但缺少 DEEPSEEK_API_KEY，PDF 导入按本地识别运行")

OLLAMA_MAX_INPUT_CHARS = _env_num("OLLAMA_MAX_INPUT_CHARS", int, "6000", minimum=500)
# 历史消息字符预算：只统计历史，不含当前问题、附件、RAG 与系统上下文。
MAX_HISTORY_CHARS = _env_num("MAX_HISTORY_CHARS", int, "24000", minimum=1000)

# 对话附件上限：单文件字节、数量与总字节；base64 后总和仍须在 DeepSeek 48 MiB 请求体以内。
MAX_ATTACHMENT_BYTES = _env_num(
    "MAX_ATTACHMENT_BYTES", int, str(10 * 1024 * 1024), minimum=1024, maximum=64 * 1024 * 1024
)
MAX_ATTACHMENT_TOTAL_BYTES = _env_num(
    "MAX_ATTACHMENT_TOTAL_BYTES",
    int,
    str(30 * 1024 * 1024),
    minimum=1024,
    maximum=64 * 1024 * 1024,
)
MAX_ATTACHMENTS_PER_MESSAGE = _env_num("MAX_ATTACHMENTS_PER_MESSAGE", int, "4", minimum=1, maximum=8)

# 文档处理（统一流水线）

# 文档整理/解析的 Provider；想改用本地模型就设 REFINE_PROVIDER=ollama。
REFINE_PROVIDER = _env_str("REFINE_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

DOC_LARGE_THRESHOLD_CHARS = _env_num(
    "DOC_LARGE_THRESHOLD_CHARS", int, "60000", minimum=1000, maximum=1000000
)  # 本地模型直接拒收的上限（截断上限另见 OLLAMA_MAX_INPUT_CHARS）

# 向量化版本：0 = 旧分块向量，1 = 单向量方案；分块索引仍以 "0" 写入 Chroma 元数据。
VECTORIZATION_VERSION_CURRENT = 1

# 重排（本地）

RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
# auto 优先 CUDA、不可用时回退 CPU；显式 cuda 加载失败也回退 CPU。
RERANKER_DEVICE = _env_str("RERANKER_DEVICE", "auto", allowed=("auto", "cpu", "cuda"))

# HuggingFace 下载：默认走国内镜像；`HF_ENDPOINT=off`（兼容 none/false/0）回官方站点，留空仍走默认镜像。
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
# 表示不走镜像、改用官方站点的取值。
_HF_ENDPOINT_OFF = {"off", "none", "false", "0", "no"}


def resolve_hf_endpoint(raw: str | None) -> str:
    """把 `HF_ENDPOINT` 的原始取值解析成最终端点，返回空串表示走官方站点。

    Args:
        raw: `HF_ENDPOINT` 的原始取值，None 或空串走默认镜像。
    """
    value = (raw or "").strip()
    if not value:
        return DEFAULT_HF_ENDPOINT
    if value.lower() in _HF_ENDPOINT_OFF:
        return ""
    return value


HF_ENDPOINT = resolve_hf_endpoint(os.getenv("HF_ENDPOINT"))

# 模型缓存默认放 data/ 下，避开全局缓存目录的写权限问题；备份时排除 data/hf_cache。
HF_HOME = os.getenv("HF_HOME", os.path.join(DATA_DIR, "hf_cache"))

# 必须在 `huggingface_hub` 导入前写入环境：它在自身 import 时即固化这两个变量，之后再设无效。
os.environ["HF_HOME"] = HF_HOME
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT
else:
    # off 时必须删掉该变量，否则 huggingface_hub 会把字符串 "off" 当端点地址去请求。
    os.environ.pop("HF_ENDPOINT", None)

# 两个上界保证加载缓慢或失败时不拖住请求；模型未就绪期间重排降级为按分数排序。
RERANKER_WAIT_SECONDS = _env_num("RERANKER_WAIT_SECONDS", float, "10.0", minimum=0.0)
RERANKER_RETRY_COOLDOWN_SECONDS = _env_num("RERANKER_RETRY_COOLDOWN_SECONDS", float, "300.0", minimum=0.0)

# RAG（检索增强生成）

DEFAULT_CHUNK_SIZE = _env_num("DEFAULT_CHUNK_SIZE", int, "500", minimum=100, maximum=4000)
DEFAULT_CHUNK_OVERLAP = _env_num("DEFAULT_CHUNK_OVERLAP", int, "100", minimum=0, maximum=1000)
# 启动即校验分块参数，避免惰性导入的 chunker 到首次切文档才报错。
if DEFAULT_CHUNK_OVERLAP >= DEFAULT_CHUNK_SIZE:
    raise ValueError(
        f"DEFAULT_CHUNK_OVERLAP ({DEFAULT_CHUNK_OVERLAP}) must be < DEFAULT_CHUNK_SIZE ({DEFAULT_CHUNK_SIZE})"
    )
RAG_TOP_K = _env_num("RAG_TOP_K", int, "10", minimum=1, maximum=100)
RAG_RERANK_TOP_K = _env_num("RAG_RERANK_TOP_K", int, "5", minimum=1, maximum=100)

# 交叉编码器重排是检索中最慢的一环，下列开关给它设工作量上界。
RAG_RERANK_ENABLED = os.getenv("RAG_RERANK_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
RAG_RERANK_MAX_CANDIDATES = _env_num("RAG_RERANK_MAX_CANDIDATES", int, "8", minimum=1, maximum=200)

# 图书数据源

# db 查本地库，online 查 OPAC；ONLINE_DATA_MODE=off 时无论写什么都强制回退 db。
_configured_book_source = _env_str(
    "BOOK_DATA_SOURCE",
    "online" if ONLINE_DATA_ENABLED else "db",
    allowed=("db", "online"),
)
if not ONLINE_DATA_ENABLED and _configured_book_source != "db":
    logger.warning("ONLINE_DATA_MODE=off：忽略 BOOK_DATA_SOURCE=%s，使用本地 db", _configured_book_source)
BOOK_DATA_SOURCE = _configured_book_source if ONLINE_DATA_ENABLED else "db"
OPAC_BASE_URL = os.getenv("OPAC_BASE_URL", "http://catalog.xujc.com")
OPAC_TIMEOUT_SECONDS = _env_num("OPAC_TIMEOUT_SECONDS", float, "15.0", minimum=1.0)
# 馆藏检索 FTS5 开关：关闭或索引未就绪时自动回退到两段扫描。
BOOK_SEARCH_FTS_ENABLED = os.getenv("BOOK_SEARCH_FTS_ENABLED", "").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

# 图书馆官网热门/推荐快照：启动即同步一次，之后按间隔刷新，失败保留上一份快照。
CATALOG_HIGHLIGHTS_SYNC_ENABLED = ONLINE_DATA_ENABLED and os.getenv(
    "CATALOG_HIGHLIGHTS_SYNC_ENABLED", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS = _env_num(
    "CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS", float, "6.0", minimum=0.5
)

# 联网搜索可插拔后端：bocha（默认）/ baidu / searxng / deepseek / none。
_configured_search_provider = _env_str(
    "SEARCH_PROVIDER",
    "bocha",
    allowed=("bocha", "baidu", "searxng", "deepseek", "none", "off", "disabled"),
)
if not ONLINE_DATA_ENABLED and _configured_search_provider not in {"none", "off", "disabled"}:
    logger.warning(
        "ONLINE_DATA_MODE=off：忽略 SEARCH_PROVIDER=%s，联网搜索已关闭", _configured_search_provider
    )
SEARCH_PROVIDER = _configured_search_provider if ONLINE_DATA_ENABLED else "none"
SEARCH_TIMEOUT_SECONDS = _env_num("SEARCH_TIMEOUT_SECONDS", float, "10.0", minimum=1.0)

BOCHA_API_KEY = os.getenv("BOCHA_API_KEY", "").strip()
BOCHA_BASE_URL = os.getenv("BOCHA_BASE_URL", "https://api.bochaai.com")

# 千帆 v2 AI Search 用单个 bearer API key 认证。
BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "").strip()
BAIDU_SEARCH_URL = os.getenv("BAIDU_SEARCH_URL", "https://qianfan.baidubce.com/v2/ai_search/web_search")

SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")

# DeepSeek 官方网页搜索与抓取：独立密钥/基址留空时回落到对话配置，按成功请求计费。
DEEPSEEK_SEARCH_API_KEY = os.getenv("DEEPSEEK_SEARCH_API_KEY", "").strip() or DEEPSEEK_API_KEY
DEEPSEEK_SEARCH_BASE_URL = os.getenv("DEEPSEEK_SEARCH_BASE_URL", "").strip() or DEEPSEEK_BASE_URL
DEEPSEEK_SEARCH_BASE_URL = DEEPSEEK_SEARCH_BASE_URL.rstrip("/")
# 默认 0：需要正文时优先用 fetch_web_page 只抓最相关的链接，避免撑大上下文。
DEEPSEEK_SEARCH_NEED_CONTENT = os.getenv("DEEPSEEK_SEARCH_NEED_CONTENT", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 每条 Search 结果注入模型的正文上限（仅 need_content=1 时生效）。
DEEPSEEK_SEARCH_CONTENT_MAX_CHARS = _env_num(
    "DEEPSEEK_SEARCH_CONTENT_MAX_CHARS", int, "1200", minimum=200, maximum=8000
)

# DeepSeek Fetch：把单个网页抓成 Markdown，供 fetch_web_page 工具使用。
DEEPSEEK_FETCH_ENABLED = ONLINE_DATA_ENABLED and os.getenv(
    "DEEPSEEK_FETCH_ENABLED", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
DEEPSEEK_FETCH_TIMEOUT_SECONDS = _env_num("DEEPSEEK_FETCH_TIMEOUT_SECONDS", float, "20.0", minimum=1.0)
DEEPSEEK_FETCH_MAX_CHARS = _env_num("DEEPSEEK_FETCH_MAX_CHARS", int, "6000", minimum=500, maximum=50000)

# 微信公众号同步：api 需已认证服务号凭据，默认 none 关闭自动同步。
_configured_wechat_provider = _env_str(
    "WECHAT_SYNC_PROVIDER", "none", allowed=("api", "none", "off", "disabled")
)
if not ONLINE_DATA_ENABLED and _configured_wechat_provider not in {"none", "off", "disabled"}:
    logger.warning(
        "ONLINE_DATA_MODE=off：忽略 WECHAT_SYNC_PROVIDER=%s，自动同步已关闭", _configured_wechat_provider
    )
WECHAT_SYNC_PROVIDER = _configured_wechat_provider if ONLINE_DATA_ENABLED else "none"
WECHAT_APP_ID = os.getenv("WECHAT_APP_ID", "").strip()
WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET", "").strip()

# 认证（JWT）
ALGORITHM = "HS256"
# 7 天；改大有效期会让已泄露 token 活得更久。
ACCESS_TOKEN_EXPIRE_MINUTES = _env_num(
    "ACCESS_TOKEN_EXPIRE_MINUTES", int, str(60 * 24 * 7), minimum=1, maximum=43200
)

# 已泄漏的密钥（出现在本仓库 git 历史里）必须拒绝启动，不能静默接受。
_COMPROMISED_SECRET_KEYS = frozenset(
    {
        "fcf325936ba24b0c976e21a44bc731758678dc7ca4a3cbe11cbf0b03925cac74",
        "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4",
    }
)
_MIN_SECRET_KEY_BYTES = 32


def _validate_secret_key(key: str) -> str:
    """拒绝已泄漏（在本仓库 git 历史里出现过）或长度不足的密钥。"""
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
    """返回环境变量里的 SECRET_KEY，没有就生成一个并持久化到 `data/runtime/.secret_key`。"""
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return _validate_secret_key(env_key)

    try:
        if os.path.exists(_SECRET_KEY_FILE):
            with open(_SECRET_KEY_FILE, encoding="utf-8") as fh:
                stored = fh.read().strip()
            # 持久化的密钥本身也可能是泄漏值，读出来也要校验一次。
            if stored:
                return _validate_secret_key(stored)
            logger.warning("Ignoring empty SECRET_KEY file at %s", _SECRET_KEY_FILE)

        generated = secrets.token_hex(32)
        os.makedirs(_RUNTIME_DIR, exist_ok=True)
        # 用 O_EXCL 避免并发启动的进程各自创建并认领不同的密钥。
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
    except OSError as exc:  # pragma: no cover —— 取决于文件系统
        logger.error(
            "Could not persist a generated SECRET_KEY (%s); using an ephemeral key. "
            "Sessions will not survive a restart until SECRET_KEY is set.",
            exc,
        )
        return secrets.token_hex(32)


SECRET_KEY = _load_or_create_secret_key()

# CORS 与上传

CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
MAX_UPLOAD_SIZE_MB = _env_num("MAX_UPLOAD_SIZE_MB", int, "50", minimum=1, maximum=2048)

# 最新消息（官网栏目同步）

# 启动时立即同步一次，之后按间隔执行（`main.py` 的 lifespan）；测试与 CI 应关闭。
LATEST_NEWS_SYNC_ENABLED = ONLINE_DATA_ENABLED and os.getenv(
    "LATEST_NEWS_SYNC_ENABLED", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
LATEST_NEWS_SYNC_INTERVAL_HOURS = _env_num("LATEST_NEWS_SYNC_INTERVAL_HOURS", float, "1.0", minimum=1.0)

# 图书馆官网内容（服务指南 / 规章制度 / 阅读活动档案）：仅 ONLINE_DATA_MODE=on 时允许抓取与写入。
OFFICIAL_CONTENT_SYNC_ENABLED = ONLINE_DATA_ENABLED and os.getenv(
    "OFFICIAL_CONTENT_SYNC_ENABLED", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS = _env_num(
    "OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS", float, "24.0", minimum=1.0
)
OFFICIAL_CONTENT_MONTHS = _env_num("OFFICIAL_CONTENT_MONTHS", int, "24", minimum=1, maximum=120)

# LLM 调用策略
LLM_RETRY_COUNT = _env_num("LLM_RETRY_COUNT", int, "2", minimum=0, maximum=10)
# 单次 HTTP 调用的连接/读取超时；OpenAI 客户端与 Ollama 客户端共用这两个上限。
LLM_CONNECT_TIMEOUT_SECONDS = _env_num(
    "LLM_CONNECT_TIMEOUT_SECONDS", float, "10.0", minimum=1.0, maximum=120.0
)
LLM_READ_TIMEOUT_SECONDS = _env_num("LLM_READ_TIMEOUT_SECONDS", float, "180.0", minimum=1.0, maximum=1800.0)
# 一次 `run_llm` 的总预算；0 表示不额外限制，普通解读/推广在调用点用更小的 timeout 覆盖。
LLM_TOTAL_TIMEOUT_SECONDS = _env_num("LLM_TOTAL_TIMEOUT_SECONDS", float, "240.0", minimum=0.0, maximum=7200.0)
# LLM 专用线程池：与默认执行器、RAG 池隔离，避免互相拖住。
LLM_EXECUTOR_THREADS = _env_num("LLM_EXECUTOR_THREADS", int, "4", minimum=1, maximum=16)


def ensure_directories() -> None:
    """按需创建数据目录与上传目录。"""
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

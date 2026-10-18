"""应用配置。

所有配置都从环境变量读取并带默认值，同时自动加载 ``backend/.env``
（参见 ``backend/.env.example``）。
"""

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
    """读取数值型环境变量，出错时报出变量名。

    裸 ``int(os.getenv(...))`` 只会抛 ``invalid literal for int() with base 10:
    'abc'``，看不出是哪个变量写错了；这里顺带校验上下界，
    ``MAX_UPLOAD_SIZE_MB=0``、``RAG_RERANK_MAX_CANDIDATES=-1`` 这类值会在启动时
    就失败，而不是静默改变行为。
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
    """读取字符串型环境变量，可限定取值集合。"""
    value = os.getenv(name, default).strip().lower()
    if allowed is not None and value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, got {value!r}")
    return value


# ============================================================
# 路径
# ============================================================
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)  # backend/ 目录
_DATA_DIR = os.path.join(_PROJECT_DIR, "data")

SQLITE_DB_PATH = os.path.join(_DATA_DIR, "library.db")
# 可覆盖，便于测试与 CI 指向临时目录。此前向量库没有任何环境变量开关，
# `pytest` 直接读写**生产**的 `data/chroma_db`（一个
# `POST /special-collections/reindex` 用例真的往线上集合写了向量），
# 两个并发测试还会互相抢同一个目录。
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", os.path.join(_DATA_DIR, "chroma_db"))
CHECKPOINT_DB_PATH = os.path.join(_DATA_DIR, "checkpoints.db")
UPLOAD_DIR = os.path.join(_PROJECT_DIR, "uploads")
_SECRET_KEY_FILE = os.path.join(_DATA_DIR, ".secret_key")

# ============================================================
# 服务端
# ============================================================
HOST = os.getenv("HOST", "127.0.0.1")
PORT = _env_num("PORT", int, "8000", minimum=1, maximum=65535)
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")
# 只信任显式配置的反向代理传来的转发头。逗号分隔，可写 IP 或 CIDR；
# 留空表示直接使用对端地址 —— 这是安全的默认值，直连部署不要设它。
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
# 数据库 —— 只支持 SQLite
# ============================================================
# 本项目只支持 SQLite。Postgres/MySQL 支持及其带来的耦合是刻意移除的，
# 见 backend/README.md。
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
# 对话 Provider 选择
# ============================================================
# "deepseek" —— DeepSeek 在线 API（默认，需要 DEEPSEEK_API_KEY）
# "ollama"   —— 本地 Ollama（离线开发 / 兜底）
LLM_PROVIDER = _env_str("LLM_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

# Ollama —— LLM_PROVIDER=ollama 时作为对话 Provider，任何模式下都作为嵌入后端。
#
# 刻意写 127.0.0.1 而不是 "localhost"：Ollama 只绑 IPv4，而 Windows 上
# `localhost` 先解析到 `::1`，于是新建到 "localhost:11434" 的 TCP 连接会先付
# 一次约 2.05 秒的回退才到达服务端（实测 2067 ms 对 15 ms）。`ollama` 客户端
# 会复用连接，代价只落在进程的第一次调用上；但任何「每请求新建连接」的代码
# 路径都会每次都付。写死字面地址可以整类消除这个问题。
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")

# 对话模型名。LLM_PROVIDER=ollama 时按 Ollama tag 解释。
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.5:4b")
LLM_TEMPERATURE = _env_num("LLM_TEMPERATURE", float, "0.7", minimum=0.0, maximum=2.0)

# ============================================================
# DeepSeek（在线对话 API）
# ============================================================
# 模型 id。注意：`deepseek-v4-flash` 是**已退役**别名，DeepSeek 仍接受，但实际
# 由 DeepSeek-V4.1-Flash 提供服务；当前 id 是 `deepseek-flash`。
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

# 思考模式。DeepSeek 默认开启（effort=high），但带 `tools` 的请求要求每一轮都
# 回传 `reasoning_content`，否则返回 HTTP 400。本 Agent 每轮都发 tools，所以
# 默认关闭思考：既避开这一类失败，也缩短首 token 时间、降低成本。注意思考
# 开启时 `temperature` 会被忽略。
# 设 DEEPSEEK_THINKING=enabled 可重新打开。
DEEPSEEK_THINKING = _env_str("DEEPSEEK_THINKING", "disabled", allowed=("enabled", "disabled"))

DEEPSEEK_MAX_INPUT_CHARS = _env_num("DEEPSEEK_MAX_INPUT_CHARS", int, "100000", minimum=1000)
MAX_LLM_INPUT_CHARS = _env_num("MAX_LLM_INPUT_CHARS", int, "6000", minimum=500)

# ============================================================
# 文档处理 —— 统一流水线
# ============================================================
# 由哪个 Provider 整理/解析上传的文档。这是管理员触发的一次性操作，DeepSeek 的
# 成本有界，通常值得换取更好的质量与大得多的上下文窗口。
# 想改用本地模型就设 REFINE_PROVIDER=ollama。
REFINE_PROVIDER = _env_str("REFINE_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

DOC_LARGE_THRESHOLD_CHARS = 60000  # 本地模型直接拒收的上限（截断上限另见 MAX_LLM_INPUT_CHARS）

# knowledge_entries 的向量化版本：0 = 旧的分块向量（一条内容多个向量），
# 1 = 现在的单向量方案。分块索引仍以 "0" 写入 Chroma 元数据。
VECTORIZATION_VERSION_CURRENT = 1

# ============================================================
# 重排（本地）
# ============================================================
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")

# HuggingFace 下载设置。
#
# **默认走国内镜像 `hf-mirror.com`。** 国内直连 huggingface.co 经常在 TLS 握手或
# 传输中途断掉（`SSL: UNEXPECTED_EOF_WHILE_READING`），表现为重排模型下载失败、
# RAG 静默降级为按向量分数排序 —— 第一次部署时尤其容易撞上。
#
# 曾经这里默认留空，理由写的是「镜像与当前 huggingface_hub 不兼容，
# 每次下载都以 Distant resource does not seem to be on huggingface.co 失败」。
# **该结论在 huggingface_hub 1.15.0 上已不成立**（实测：`get_hf_file_metadata`
# 通过元数据校验，`hf_hub_download` 从镜像真实取回 config.json 795 字节）。
# 注意镜像对小文件会 302 回 huggingface.co 的 resolve-cache，所以它是「缓解」
# 而不是「彻底绕开」—— 但握手阶段那几次失败正是它挡掉的。
#
# 关掉镜像：`HF_ENDPOINT=off`（也接受 none / false / 0，大小写不敏感）。
# 换成别的镜像：直接填 URL。留空视为未设置，仍然走默认镜像。
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
#: 表示「不走镜像，用官方站点」的取值。
_HF_ENDPOINT_OFF = {"off", "none", "false", "0", "no"}


def resolve_hf_endpoint(raw: str | None) -> str:
    """把 `HF_ENDPOINT` 的原始取值解析成最终端点；返回空串表示走官方站点。

    抽成纯函数是为了能直接测「关掉镜像」这条分支 —— 模块级 `os.getenv` 只在
    导入时求值一次，测试里没法既覆盖默认值又覆盖覆盖值。
    """
    value = (raw or "").strip()
    if not value:
        return DEFAULT_HF_ENDPOINT
    if value.lower() in _HF_ENDPOINT_OFF:
        return ""
    return value


HF_ENDPOINT = resolve_hf_endpoint(os.getenv("HF_ENDPOINT"))

# 下载模型的缓存位置。默认放在 data/ 下，而不是全局 ~/.cache/huggingface ——
# 某些 Windows 环境下应用账号对它没有写权限（WinError 5）。data/ 已 gitignore，
# 备份时排除 data/hf_cache（约 2 GB），删掉它即可强制重新下载。
HF_HOME = os.getenv("HF_HOME", os.path.join(_DATA_DIR, "hf_cache"))

# **在这里**、也就是导入链的最上游把它们写进进程环境：`huggingface_hub` 在
# **它自己 import 时**读一次 HF_HOME 与 HF_ENDPOINT 并固化进 `constants`，
# 之后再设环境变量完全无效。
#
# 这是真实发生过的静默失败：原先设在 `reranker_service` 里，但 `import app.main`
# 的模块级导入链会先把 `huggingface_hub` 拉进来，而它们跑在 lifespan 导入
# `reranker_service` **之前**。于是 HF_HUB_CACHE 早已固化到不可写的
# ~/.cache/huggingface，重排报 WinError 5，RAG **静默降级**为按向量分数排序。
#
# 用赋值而不是 setdefault：上面的值已经反映了运维设置，那种情况下这里是空操作，
# 同时消除了「外部残留值静默获胜」的坑。
os.environ["HF_HOME"] = HF_HOME
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT
else:
    # `HF_ENDPOINT=off` 时必须**删掉**它：留着的话 huggingface_hub 会把字符串
    # "off" 当成端点地址去请求。
    os.environ.pop("HF_ENDPOINT", None)

# 重排模型从磁盘/HuggingFace 加载。两个上界保证冷启动、缓慢或损坏的下载
# 不会拖住用户请求：
#   RERANKER_WAIT_SECONDS   —— 一次检索最多等正在进行的加载多久
#   RERANKER_RETRY_COOLDOWN —— 两次加载尝试之间的最小间隔，让失败的下载
#                              偶尔重试，而不是每次请求都重试
# 模型未就绪期间，重排降级为简单按分数排序。
RERANKER_WAIT_SECONDS = _env_num("RERANKER_WAIT_SECONDS", float, "10.0", minimum=0.0)
RERANKER_RETRY_COOLDOWN = _env_num("RERANKER_RETRY_COOLDOWN", float, "300.0", minimum=0.0)

# ============================================================
# RAG（检索增强生成）
# ============================================================
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 100
RAG_TOP_K = _env_num("RAG_TOP_K", int, "10", minimum=1, maximum=100)
RAG_RERANK_TOP_K = _env_num("RAG_RERANK_TOP_K", int, "5", minimum=1, maximum=100)

# 交叉编码器重排是检索中最慢的一环，但这里此前的数字
# （「~1.6s/候选，20 个候选约 32s」）错了约 9 倍，导致
# `RAG_RERANK_MAX_CANDIDATES` 被设得过于保守。在 i7-12700H 上用
# `BAAI/bge-reranker-v2-m3`（567M 参数，14 个 torch 线程）实测：
#
#   1 对                    ~180 ms
#   8 对（一次 predict）    ~1.4 s      <- 默认上限下每轮的工作量
#   20 对                   ~3.5 s
#
# 同一台机器上嵌入 + ChromaDB 查询合计约 90 ms（`embed_query` 12 ms，
# 8 个分块的 `embed_documents` 71 ms），所以重排约占检索延迟的 95%，
# 下面这些开关就是给它设的上界。
#
#   RAG_RERANK_ENABLED=0        -> 完全跳过重排（检索约 0.1s）
#   RAG_RERANK_MAX_CANDIDATES=8 -> CPU 上约 1.4s（默认）
#   RAG_RERANK_MAX_CANDIDATES=4 -> CPU 上约 0.7s
#
# 换成 278M 的重排模型（`BAAI/bge-reranker-base`）在同一上限下实测快约 5 倍，
# 在 12 条中文用例上看不出质量差异。
RAG_RERANK_ENABLED = os.getenv("RAG_RERANK_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
RAG_RERANK_MAX_CANDIDATES = _env_num("RAG_RERANK_MAX_CANDIDATES", int, "8", minimum=1, maximum=200)

# ============================================================
# 图书数据源
# ============================================================
# "db"     —— 查本地 SQLite 库（默认）
# "online" —— 查 OPAC 目录 API
BOOK_DATA_SOURCE = _env_str("BOOK_DATA_SOURCE", "db", allowed=("db", "online"))
CATALOG_API_BASE = os.getenv("CATALOG_API_BASE", "http://catalog.xujc.com")
CATALOG_TIMEOUT = _env_num("CATALOG_TIMEOUT", float, "15.0", minimum=1.0)

# ============================================================
# 联网搜索
# ============================================================
# 可插拔的搜索后端，不需要容器。
#   "bocha"    —— 博查 Web Search API（默认，需要 BOCHA_API_KEY）
#   "baidu"    —— 百度千帆搜索（每日免费额度，需要 BAIDU_API_KEY/SECRET）
#   "searxng"  —— 自建/远端 SearXNG（需要 SEARXNG_BASE_URL）
#   "deepseek" —— DeepSeek 官方 Search API（复用 DEEPSEEK_API_KEY，按成功请求计费）
#   "none"     —— 关闭联网搜索工具
SEARCH_PROVIDER = _env_str(
    "SEARCH_PROVIDER",
    "bocha",
    allowed=("bocha", "baidu", "searxng", "deepseek", "none", "off", "disabled"),
)
SEARCH_TIMEOUT = _env_num("SEARCH_TIMEOUT", float, "10.0", minimum=1.0)

BOCHA_API_KEY = os.getenv("BOCHA_API_KEY", "").strip()
BOCHA_BASE_URL = os.getenv("BOCHA_BASE_URL", "https://api.bochaai.com")

# 千帆 v2 AI Search 用单个 bearer API key 认证。
BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "").strip()
BAIDU_SEARCH_URL = os.getenv("BAIDU_SEARCH_URL", "https://qianfan.baidubce.com/v2/ai_search/web_search")

SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://localhost:8080")

# DeepSeek 官方网页搜索与抓取：https://api-docs.deepseek.com/zh-cn/guides/search
# Search 与 Fetch 共用 DeepSeek 凭据；独立密钥/基址留空时回落到对话配置。
# 按成功请求次数计费（Search 与 Fetch 各 5 元 / 1000 次），与返回条数和正文长度
# 无关；账号级 QPS 各 5。失败、空结果与超时不计费。
DEEPSEEK_SEARCH_API_KEY = os.getenv("DEEPSEEK_SEARCH_API_KEY", "").strip() or DEEPSEEK_API_KEY
DEEPSEEK_SEARCH_BASE_URL = os.getenv("DEEPSEEK_SEARCH_BASE_URL", "").strip() or DEEPSEEK_BASE_URL
DEEPSEEK_SEARCH_BASE_URL = DEEPSEEK_SEARCH_BASE_URL.rstrip("/")
# 1 时 Search 直接返回网页正文（更长、更慢；单次价格不变）。默认 0：
# 需要正文时优先用 fetch_web_page 只抓最相关的链接，避免每次搜索都撑大上下文。
DEEPSEEK_SEARCH_NEED_CONTENT = os.getenv("DEEPSEEK_SEARCH_NEED_CONTENT", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 每条 Search 结果注入模型的正文上限（仅 need_content=1 时生效）。
DEEPSEEK_SEARCH_CONTENT_CHARS = _env_num(
    "DEEPSEEK_SEARCH_CONTENT_CHARS", int, "1200", minimum=200, maximum=8000
)

# DeepSeek Fetch：把单个网页抓成 Markdown，供 fetch_web_page 工具使用。
DEEPSEEK_FETCH_ENABLED = os.getenv("DEEPSEEK_FETCH_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
DEEPSEEK_FETCH_TIMEOUT = _env_num("DEEPSEEK_FETCH_TIMEOUT", float, "20.0", minimum=1.0)
DEEPSEEK_FETCH_MAX_CHARS = _env_num("DEEPSEEK_FETCH_MAX_CHARS", int, "6000", minimum=500, maximum=50000)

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
# 认证（JWT）
# ============================================================
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 天

# 绝不允许用来签 token 的密钥。这些值曾被提交进本仓库的 git 历史
# （docker-compose.yml、backend/.env.example），任何拿到源码的人都能为任意
# 账号伪造 JWT —— 包括管理员。这里选择**大声拒绝**而不是静默接受。
_COMPROMISED_SECRET_KEYS = frozenset(
    {
        "fcf325936ba24b0c976e21a44bc731758678dc7ca4a3cbe11cbf0b03925cac74",
        "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4",
    }
)
_MIN_SECRET_KEY_BYTES = 32


def _validate_secret_key(key: str) -> str:
    """拒绝已泄漏、过弱或明显是占位符的密钥。"""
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
    """返回环境变量里的 SECRET_KEY，没有就生成一个并持久化。

    硬编码默认值等于让任何拿到源码的人伪造合法 JWT，而纯随机、每进程一个的
    密钥又会让每次重启都失效所有会话。所以生成一次并持久化到
    data/.secret_key（已 gitignore）。
    """
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return _validate_secret_key(env_key)

    try:
        if os.path.exists(_SECRET_KEY_FILE):
            with open(_SECRET_KEY_FILE, encoding="utf-8") as fh:
                stored = fh.read().strip()
            # 持久化的密钥本身也可能是泄漏值（例如从旧的 .env.example 抄来的），
            # 所以读出来也要校验一次。
            if stored:
                return _validate_secret_key(stored)
            logger.warning("Ignoring empty SECRET_KEY file at %s", _SECRET_KEY_FILE)

        generated = secrets.token_hex(32)
        os.makedirs(_DATA_DIR, exist_ok=True)
        # 用 O_EXCL：两个同时启动的进程不能都创建文件、然后各自认一个密钥，
        # 那会产生随机的 401。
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

# ============================================================
# CORS 与上传
# ============================================================
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
MAX_UPLOAD_SIZE_MB = _env_num("MAX_UPLOAD_SIZE_MB", int, "50", minimum=1, maximum=2048)

# ============================================================
# 最新消息：官网栏目同步
# ============================================================
# 应用启动时立即同步一次，之后每小时一次（`main.py` 的 lifespan）。
# 关掉它的场景是测试与 CI：`tests/conftest.py` 的 docstring 一直写着
# "Tests are offline by design: no network"，但这条循环会真的去抓
# library.xujc.com 的三个栏目、并对新条目调用 LLM 审批 —— 实测整套测试因此
# 卡住十几分钟、CPU 只走了 9 秒（全在等网络）。默认保持开启，生产行为不变。
LATEST_NEWS_SYNC_ENABLED = os.getenv("LATEST_NEWS_SYNC_ENABLED", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

# ============================================================
# LLM 调用策略
# ============================================================
LLM_RETRY_COUNT = _env_num("LLM_RETRY_COUNT", int, "2", minimum=0, maximum=10)


def ensure_directories() -> None:
    """按需创建数据目录与上传目录。"""
    os.makedirs(_DATA_DIR, exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)

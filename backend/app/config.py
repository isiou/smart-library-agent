"""应用配置：所有配置项从环境变量读取并带默认值。

同时自动加载 `backend/.env`（参见 `backend/.env.example`）。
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

    裸 `int(os.getenv(...))` 只会抛 `invalid literal for int() with base 10:
    'abc'`，看不出是哪个变量写错了；这里顺带校验上下界，
    `MAX_UPLOAD_SIZE_MB=0`、`RAG_RERANK_MAX_CANDIDATES=-1` 这类值会在启动时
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


# 在线数据开关：off 完全使用本地/演示数据；on 才允许所有外部数据能力。
# 这是总开关，优先于 BOOK_DATA_SOURCE、各类 SYNC_ENABLED 与 SEARCH_PROVIDER。
ONLINE_DATA_MODE = _env_str("ONLINE_DATA_MODE", "off", allowed=("off", "on"))
ONLINE_DATA_ENABLED = ONLINE_DATA_MODE == "on"


# 路径

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.dirname(_APP_DIR)  # backend/ 目录
_DATA_DIR = os.path.join(_PROJECT_DIR, "data")

SQLITE_DB_PATH = os.path.join(_DATA_DIR, "library.db")
# 上传原文件的本地副本目录。后续接 OSS 时只替换存储实现，元数据仍落数据库。
ATTACHMENT_STORAGE_DIR = os.getenv("ATTACHMENT_STORAGE_DIR", os.path.join(_DATA_DIR, "attachments"))
# 网页图片缓存：按内容哈希存放，由同源端点读取；可覆盖以适配测试或迁移。
WEB_IMAGE_CACHE_DIR = os.getenv("WEB_IMAGE_CACHE_DIR", os.path.join(_DATA_DIR, "web_images"))
# 可覆盖，便于测试与 CI 指向临时目录。
# 回归绊线：向量库必须有独立开关。没有它时 `pytest` 会直接读写生产的
# `data/chroma_db`（一个 `POST /special-collections/reindex` 用例真的往线上
# 集合写了向量），两个并发测试还会互相抢同一个目录。
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", os.path.join(_DATA_DIR, "chroma_db"))
# checkpoint 与上传目录同样可覆盖：测试进程必须指向 `data/.pytest/p<pid>/`，
# 否则会话状态与上传文件会落到生产目录。
CHECKPOINT_DB_PATH = os.getenv("CHECKPOINT_DB_PATH", os.path.join(_DATA_DIR, "checkpoints.db"))
UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(_PROJECT_DIR, "uploads"))
_SECRET_KEY_FILE = os.path.join(_DATA_DIR, ".secret_key")

# 服务端
HOST = os.getenv("HOST", "127.0.0.1")
PORT = _env_num("PORT", int, "8000", minimum=1, maximum=65535)
RELOAD = os.getenv("RELOAD", "").lower() in ("1", "true", "yes")
# 默认口令与无 TLS 只允许本机/内网演示。绑定非 loopback 时必须显式放行，
# 避免把演示配置直接暴露到公网。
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

# 数据库（只支持 SQLite）

# 本项目只支持 SQLite。Postgres/MySQL 支持及其带来的耦合是刻意移除的，
# 见 `backend/README.md`。
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{SQLITE_DB_PATH}")


def sqlite_file_path() -> str:
    """返回 `DATABASE_URL` 实际指向的那个 SQLite 文件。

    数据脚本必须用它，不要拼 `data/library.db`。

    回归绊线：脚本容易出现「写库走 `DATABASE_URL`、读参考数据走硬编码路径」
    的错配。两者不同时要么外键失败，要么更糟——凑巧存在同名 id，
    于是静默生成指向错误书籍的记录。
    """
    if DATABASE_URL.startswith("sqlite"):
        _, _, tail = DATABASE_URL.partition(":///")
        if tail:
            return tail
    return SQLITE_DB_PATH


# 对话 Provider 选择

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
# 嵌入调用必须有时间上界：Ollama 挂住时，默认不设超时会让每一个请求都往默认线程
# 执行器里压一个永不返回的线程，检索随之全部排队（重排那边的同类上界是
# `RERANKER_WAIT_SECONDS`）。取 120 秒是因为批量入库会把一个条目的全部分块放在
# 一次调用里，太紧会让重建索引失败而不是变慢。
EMBEDDING_TIMEOUT_SECONDS = _env_num("EMBEDDING_TIMEOUT_SECONDS", int, "120", minimum=1, maximum=600)
# Ollama 默认在空闲 5 分钟后卸载嵌入模型，下一次语义检索要重新加载 664 MB，
# 实测首次调用从约 0.07 秒变成约 2 秒。保留 30 分钟覆盖常见的连续检索场景；
# -1 表示永久保留，0 表示沿用 Ollama 自身的默认值。
EMBEDDING_KEEP_ALIVE_SECONDS = _env_num(
    "EMBEDDING_KEEP_ALIVE_SECONDS", int, "1800", minimum=-1, maximum=86400
)

# 对话模型名。LLM_PROVIDER=ollama 时按 Ollama tag 解释。
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen3.5:4b")
LLM_TEMPERATURE = _env_num("LLM_TEMPERATURE", float, "0.7", minimum=0.0, maximum=2.0)

# DeepSeek（在线对话 API）

# 模型 id。`deepseek-v4-flash` 是已退役别名，DeepSeek 仍接受，但实际由
# DeepSeek-V4.1-Flash 提供服务；当前 id 是 `deepseek-flash`，不要写回旧别名。
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

# 深度思考开关是否开放。它只决定“前端是否显示开关、后端是否接受 deep_think”；
# 每条消息默认仍然不思考，用户在对话页手动开启。disabled 时前端隐藏并强制关闭。
# 开启后的推理强度由 DEEPSEEK_REASONING_EFFORT 决定。
DEEPSEEK_THINKING = _env_str("DEEPSEEK_THINKING", "enabled", allowed=("enabled", "disabled"))
DEEPSEEK_REASONING_EFFORT = _env_str("DEEPSEEK_REASONING_EFFORT", "high", allowed=("low", "high", "max"))

DEEPSEEK_MAX_INPUT_CHARS = _env_num("DEEPSEEK_MAX_INPUT_CHARS", int, "100000", minimum=1000)
OLLAMA_MAX_INPUT_CHARS = _env_num("OLLAMA_MAX_INPUT_CHARS", int, "6000", minimum=500)
# 历史消息字符预算：只统计历史，不含当前问题、附件、RAG 与系统上下文。
MAX_HISTORY_CHARS = _env_num("MAX_HISTORY_CHARS", int, "24000", minimum=1000)

# 对话附件：单文件上限、消息内文件数量与所有附件原始字节总和。
# base64 后体积约为原始的 4/3；总和封顶 30 MB 仍在 DeepSeek 48 MiB 请求体以内。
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

# 由哪个 Provider 整理/解析上传的文档。这是管理员触发的一次性操作，DeepSeek 的
# 成本有界，通常值得换取更好的质量与大得多的上下文窗口。
# 想改用本地模型就设 REFINE_PROVIDER=ollama。
REFINE_PROVIDER = _env_str("REFINE_PROVIDER", "deepseek", allowed=("deepseek", "ollama"))

DOC_LARGE_THRESHOLD_CHARS = _env_num(
    "DOC_LARGE_THRESHOLD_CHARS", int, "60000", minimum=1000, maximum=1000000
)  # 本地模型直接拒收的上限（截断上限另见 OLLAMA_MAX_INPUT_CHARS）

# knowledge_entries 的向量化版本：0 = 旧的分块向量（一条内容多个向量），
# 1 = 现在的单向量方案。分块索引仍以 "0" 写入 Chroma 元数据。
VECTORIZATION_VERSION_CURRENT = 1

# 重排（本地）

RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
# 重排执行设备。auto 优先 CUDA、不可用时用 CPU；cuda 显式指定 GPU，
# 但启动或加载失败仍回退 CPU，避免整条 RAG 因显卡不可用而不可用。
RERANKER_DEVICE = _env_str("RERANKER_DEVICE", "auto", allowed=("auto", "cpu", "cuda"))

# HuggingFace 下载设置。
#
# 默认走国内镜像 `hf-mirror.com`。国内直连 huggingface.co 经常在 TLS 握手或
# 传输中途断掉（`SSL: UNEXPECTED_EOF_WHILE_READING`），表现为重排模型下载失败、
# RAG 静默降级为按向量分数排序——第一次部署时尤其容易撞上。
#
# 回归绊线：「镜像与 huggingface_hub 不兼容，每次下载都以 Distant resource
# does not seem to be on huggingface.co 失败」这个旧结论已不成立（1.15.0 实测：
# `get_hf_file_metadata` 过元数据校验，`hf_hub_download` 从镜像真实取回
# config.json 795 字节）。镜像对部分文件会 302 回 huggingface.co 的
# resolve-cache，所以它是缓解而不是彻底绕开。
#
# 关掉镜像：`HF_ENDPOINT=off`（也接受 none / false / 0，大小写不敏感）。
# 换成别的镜像：直接填 URL。留空视为未设置，仍然走默认镜像。
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
# 表示「不走镜像，用官方站点」的取值。
_HF_ENDPOINT_OFF = {"off", "none", "false", "0", "no"}


def resolve_hf_endpoint(raw: str | None) -> str:
    """把 `HF_ENDPOINT` 的原始取值解析成最终端点；返回空串表示走官方站点。

    抽成纯函数是为了能直接测「关掉镜像」这条分支——模块级 `os.getenv` 只在
    导入时求值一次，测试里没法既覆盖默认值又覆盖覆盖值。
    """
    value = (raw or "").strip()
    if not value:
        return DEFAULT_HF_ENDPOINT
    if value.lower() in _HF_ENDPOINT_OFF:
        return ""
    return value


HF_ENDPOINT = resolve_hf_endpoint(os.getenv("HF_ENDPOINT"))

# 下载模型的缓存位置。默认放在 data/ 下，而不是全局 ~/.cache/huggingface——
# 某些 Windows 环境下应用账号对它没有写权限（WinError 5）。data/ 已 gitignore，
# 备份时排除 data/hf_cache（约 2 GB），删掉它即可强制重新下载。
HF_HOME = os.getenv("HF_HOME", os.path.join(_DATA_DIR, "hf_cache"))

# 必须在这里、也就是导入链的最上游把 HF_HOME 与 HF_ENDPOINT 写进进程环境：
# `huggingface_hub` 在它自己 import 时读一次这两个变量并固化进 `constants`，
# 之后再设环境变量完全无效。
#
# 回归绊线：这两个赋值曾设在 `reranker_service` 里，而 `import app.main` 的
# 模块级导入链会先把 `huggingface_hub` 拉进来，跑在 lifespan 导入
# `reranker_service` 之前。于是 HF_HUB_CACHE 固化到不可写的
# ~/.cache/huggingface，重排报 WinError 5，RAG 静默降级为按向量分数排序。
#
# 用赋值而不是 setdefault：上面的值已经反映了运维设置，那种情况下这里是空操作，
# 同时消除「外部残留值静默获胜」的坑。
os.environ["HF_HOME"] = HF_HOME
if HF_ENDPOINT:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT
else:
    # `HF_ENDPOINT=off` 时必须删掉它：留着的话 huggingface_hub 会把字符串
    # "off" 当成端点地址去请求。
    os.environ.pop("HF_ENDPOINT", None)

# 重排模型从磁盘/HuggingFace 加载。两个上界保证冷启动、缓慢或损坏的下载
# 不会拖住用户请求：
#   RERANKER_WAIT_SECONDS   —— 一次检索最多等正在进行的加载多久
#   RERANKER_RETRY_COOLDOWN_SECONDS —— 两次加载尝试之间的最小间隔，让失败的下载
#                              偶尔重试，而不是每次请求都重试
# 模型未就绪期间，重排降级为简单按分数排序。
RERANKER_WAIT_SECONDS = _env_num("RERANKER_WAIT_SECONDS", float, "10.0", minimum=0.0)
RERANKER_RETRY_COOLDOWN_SECONDS = _env_num("RERANKER_RETRY_COOLDOWN_SECONDS", float, "300.0", minimum=0.0)

# RAG（检索增强生成）

DEFAULT_CHUNK_SIZE = _env_num("DEFAULT_CHUNK_SIZE", int, "500", minimum=100, maximum=4000)
DEFAULT_CHUNK_OVERLAP = _env_num("DEFAULT_CHUNK_OVERLAP", int, "100", minimum=0, maximum=1000)
# chunker 是惰性导入，配错的组合要到第一次真正切文档才会被 langchain 校验出来，
# 报错还是它的文案、看不出变量名。与 TRUSTED_PROXY_IPS 同款 fail-fast：启动即指出。
if DEFAULT_CHUNK_OVERLAP >= DEFAULT_CHUNK_SIZE:
    raise ValueError(
        f"DEFAULT_CHUNK_OVERLAP ({DEFAULT_CHUNK_OVERLAP}) must be < DEFAULT_CHUNK_SIZE ({DEFAULT_CHUNK_SIZE})"
    )
RAG_TOP_K = _env_num("RAG_TOP_K", int, "10", minimum=1, maximum=100)
RAG_RERANK_TOP_K = _env_num("RAG_RERANK_TOP_K", int, "5", minimum=1, maximum=100)

# 交叉编码器重排是 CPU 检索中最慢的一环，下列上限按实测延迟定。
# 若安装 CUDA 版 torch 并设 RERANKER_DEVICE=auto，8 候选可降到约 0.10 秒；
# 下面的上界仍按 CPU 保守值保留，便于无 GPU 部署直接使用：
#
#   1 对                    ~180 ms
#   8 对（一次 predict）    ~1.4 s      <- 默认上限下每轮的工作量
#   20 对                   ~3.5 s
#
# （i7-12700H，`BAAI/bge-reranker-v2-m3`，567M 参数，14 个 torch 线程。）
# 回归绊线：这里此前写的「约 1.6s/候选，20 个候选约 32s」错了约 9 倍，
# 导致 `RAG_RERANK_MAX_CANDIDATES` 被设得过于保守。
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

# 图书数据源

# "db"     —— 查本地 SQLite 库（默认）
# "online" —— 查 OPAC 目录 API
# ONLINE_DATA_MODE=off 时无论该变量写什么，都强制回退到 db：演示数据不能依赖外网。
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

# 图书馆官网热门/推荐快照。同步抓取 OPAC 热门榜与 library.xujc.com 的七个书单栏目，
# 启动后立即同步一次，之后按间隔刷新；失败保留上一份快照。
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

# 联网搜索
# 可插拔的搜索后端，不需要容器。
#   "bocha"    —— 博查 Web Search API（默认，需要 BOCHA_API_KEY）
#   "baidu"    —— 百度千帆搜索（每日免费额度，需要 BAIDU_API_KEY/SECRET）
#   "searxng"  —— 自建/远端 SearXNG（需要 SEARXNG_BASE_URL）
#   "deepseek" —— DeepSeek 官方 Search API（复用 DEEPSEEK_API_KEY，按成功请求计费）
#   "none"     —— 关闭联网搜索工具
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

# 微信公众号同步（活动中心）
#
#   "api"  —— 微信官方 API，需已认证服务号 + WECHAT_APP_ID / WECHAT_APP_SECRET
#   "none" —— 默认。自动同步关闭，但活动中心的「批量导入链接」照样可用（零凭据）
#
# 默认取 none 而不是 api：没有凭据时选 api 只会得到一条必然失败的路径，
# 而 none 会给出可操作的提示（去配凭据，或用批量粘贴）。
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

# 绝不允许用来签 token 的密钥。这些值出现在本仓库的 git 历史里
# （docker-compose.yml、backend/.env.example），因此已是公开信息：
# 任何拿到源码的人都能为任意账号伪造 JWT——包括管理员。
# 遇到它们必须大声拒绝启动，不能静默接受。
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

# CORS 与上传

CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
MAX_UPLOAD_SIZE_MB = _env_num("MAX_UPLOAD_SIZE_MB", int, "50", minimum=1, maximum=2048)

# 最新消息（官网栏目同步）

# 应用启动时立即同步一次，之后按间隔执行（`main.py` 的 lifespan）。
# 关掉它的场景是测试与 CI：`tests/conftest.py` 的 docstring 一直写着
# "Tests are offline by design: no network"，但这条循环会真的去抓
# library.xujc.com 的三个栏目、并对新条目调用 LLM 审批，实测整套测试因此
# 卡住十几分钟、CPU 只走了 9 秒（全在等网络）。默认保持开启，生产行为不变。
LATEST_NEWS_SYNC_ENABLED = ONLINE_DATA_ENABLED and os.getenv(
    "LATEST_NEWS_SYNC_ENABLED", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
LATEST_NEWS_SYNC_INTERVAL_HOURS = _env_num("LATEST_NEWS_SYNC_INTERVAL_HOURS", float, "1.0", minimum=1.0)

# 图书馆官网内容（服务指南 / 规章制度 / 阅读活动档案）。
# 仅在 ONLINE_DATA_MODE=on 时允许抓取与写入；off 环境完全使用演示数据。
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
# 一次 `run_llm` 的总预算；0 表示不额外限制（保留旧的“只靠单次超时”行为）。
# 900 秒会让用户请求接近“永久等待”；默认 240 秒只覆盖长文档整理，普通解读/推广
# 在调用点用更小的 timeout 覆盖。
LLM_TOTAL_TIMEOUT_SECONDS = _env_num("LLM_TOTAL_TIMEOUT_SECONDS", float, "240.0", minimum=0.0, maximum=7200.0)
# LLM 专用线程池：与默认执行器、RAG 池隔离，避免互相拖住。
LLM_EXECUTOR_THREADS = _env_num("LLM_EXECUTOR_THREADS", int, "4", minimum=1, maximum=16)


def ensure_directories() -> None:
    """按需创建数据目录与上传目录。"""
    os.makedirs(_DATA_DIR, exist_ok=True)
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(ATTACHMENT_STORAGE_DIR, exist_ok=True)

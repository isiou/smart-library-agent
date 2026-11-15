"""初始化 / 启动脚本的共用工具。"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import types
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# 路径
BACKEND = Path(__file__).resolve().parent.parent.parent
ROOT = BACKEND.parent
VENV_PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
VENV_PYTHON_POSIX = BACKEND / ".venv" / "bin" / "python"
DATA_DIR = BACKEND / "data"


def venv_python() -> Path:
    """返回当前平台下虚拟解释器的路径。"""
    return VENV_PYTHON if os.name == "nt" else VENV_PYTHON_POSIX


def interpreter() -> Path:
    """返回可用的 Python 解释器路径，优先项目虚拟环境，不存在时回退当前解释器。"""
    path = venv_python()
    return path if path.exists() else Path(sys.executable)


# 配置模块
_config: types.ModuleType | None = None
_config_failed: bool = False


def config_module() -> types.ModuleType | None:
    """尝试导入并返回 `app.config` 模块，失败时记录状态返回 None，后续调用不再重试。"""
    global _config, _config_failed
    if _config is None and not _config_failed:
        try:
            if str(BACKEND) not in sys.path:
                sys.path.insert(0, str(BACKEND))
            from app import config as loaded

            _config = loaded
        except Exception as exc:  # 配置导入失败需要兜底
            warn(f"导入 app.config 失败，回退到环境变量：{exc}")
            _config_failed = True
    return _config


def setup_console() -> None:
    """将标准输出和标准错误重新配置为 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")


# 打印步骤编号
_STEP: dict[str, int] = {"n": 0}


# 打印辅助
def title(text: str) -> None:
    """打印带分隔线的标题。"""
    print()
    print("=" * 72)
    print(f"  {text}")
    print("=" * 72)


def step(text: str) -> None:
    """打印带编号的步骤标题。"""
    _STEP["n"] += 1
    print(f"\n[{_STEP['n']}] {text}")


def ok(text: str) -> None:
    """打印成功状态。"""
    print(f"    [OK] {text}")


def info(text: str) -> None:
    """打印普通信息。"""
    print(f"         {text}")


def warn(text: str) -> None:
    """打印警告信息。"""
    print(f"    [!!] {text}")


def fail(text: str) -> None:
    """打印失败信息。"""
    print(f"    [XX] {text}")


def skipped(text: str) -> None:
    """打印跳过信息。"""
    print(f"    [--] {text}")


def _cell_text(cell: object) -> str:
    """把单元格内容转成单行文本。"""
    return str(cell).replace("\n", " ")


def table(headers: list[str], rows: list[list[str]], *, indent: str = "    ") -> None:
    """打印一个简单的文本表格，单元格内的换行替换为空格。

    Args:
        headers: 表头单元格。
        rows: 表格行，每行单元格数量应与表头一致。
        indent: 每行前缀缩进。
    """
    widths = [display_width(_cell_text(h)) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], display_width(_cell_text(cell)))
    for cells in (headers, None, *rows):
        if cells is None:
            print(indent + "  ".join("-" * w for w in widths))
            continue
        parts = [
            _cell_text(cell) + " " * (widths[i] - display_width(_cell_text(cell)))
            for i, cell in enumerate(cells)
            if i < len(widths)
        ]
        print(indent + "  ".join(parts).rstrip())


def display_width(text: str) -> int:
    """按终端显示宽度计算字符串宽度。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


# 子进程
@dataclass
class Result:
    """一次子进程运行的退出码与耗时。"""

    code: int
    seconds: float

    @property
    def ok(self) -> bool:
        """是否成功退出。"""
        return self.code == 0


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """构造子进程环境变量。

    Args:
        extra: 需要覆盖或追加的环境变量。
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    # 让脚本不需要 Ollama 也能跑完数据初始化
    env.setdefault("LLM_PROVIDER", "ollama")
    env.setdefault("SEARCH_PROVIDER", "none")
    # 数据脚本不该在启动时去抓官网并调 LLM 审核
    env.setdefault("LATEST_NEWS_SYNC_ENABLED", "0")
    if extra:
        env.update(extra)
    return env


def run_script(
    args: list[str | Path],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> Result:
    """运行一个子进程并等待结束，标准输出与标准错误直接继承父进程。

    Args:
        args: 命令及参数，路径会被转换为字符串。
        cwd: 子进程工作目录，默认为后端目录。
        env: 子进程环境变量，默认为 `child_env()`。
    """
    cmd = [str(a) for a in args]
    info("$ " + " ".join(_short(c) for c in cmd))

    started = time.time()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd or BACKEND),
            env=env or child_env(),
        )
        proc.wait()
        code = proc.returncode if proc.returncode is not None else 0
        return Result(code=code, seconds=time.time() - started)
    except FileNotFoundError as exc:
        fail(f"找不到可执行文件: {exc}")
        return Result(code=127, seconds=time.time() - started)


def _short(path: str) -> str:
    """把命令行里的长路径缩短为相对项目根目录的形式。"""
    for base in (str(BACKEND), str(ROOT)):
        if path == base:
            return "."
        if path.startswith(base + os.sep):
            return "." + path[len(base) :]
    return path


def run_python(
    script: str | Path,
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> Result:
    """用项目解释器运行一个 Python 脚本。

    Args:
        script: 脚本路径，相对路径基于后端目录解析。
        *args: 传给脚本的命令行参数。
        cwd: 子进程工作目录。
        env: 子进程环境变量。
    """
    script_path = Path(script)
    if not script_path.is_absolute():
        script_path = BACKEND / script_path
    return run_script([interpreter(), script_path, *args], cwd=cwd, env=env)


# 工具函数
def which(name: str) -> str | None:
    """在 PATH 上查找可执行文件。

    Args:
        name: 可执行文件名。
    """
    return shutil.which(name)


def node_version() -> tuple[int, ...] | None:
    """返回本机 Node.js 的三段版本号，找不到时返回 None。"""
    node = which("node")
    if not node:
        return None
    try:
        out = subprocess.run(
            [node, "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        ).stdout.strip()
        return tuple(int(p) for p in out.lstrip("v").split(".")[:3])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def python_version() -> tuple[int, ...]:
    """返回当前 Python 解释器的三段版本号。"""
    v = sys.version_info
    return (v.major, v.minor, v.micro)


def http_ok(url: str, timeout: float = 2.0) -> bool:
    """检查 URL 是否有 HTTP 响应，2xx 与 4xx 都算有响应，5xx、连接失败或超时不算。

    Args:
        url: 要检查的 URL。
        timeout: 超时秒数。
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 500
    except (urllib.error.URLError, OSError, ValueError):
        return False


def health_ready(url: str, timeout: float = 1.5) -> bool:
    """检查 URL 是否返回 HTTP 200。

    Args:
        url: 要检查的 URL。
        timeout: 超时秒数。
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def any_http_ok(urls: list[str], timeout: float = 1.5) -> bool:
    """任一 URL 有响应即返回 True。

    Args:
        urls: 候选 URL 列表。
        timeout: 每个 URL 的超时秒数。
    """
    return any(http_ok(url, timeout=timeout) for url in urls)


def local_urls(port: int, path: str = "/") -> list[str]:
    """返回本机访问某个端口的三个候选地址。

    Args:
        port: 端口号。
        path: URL 路径。
    """
    return [
        f"http://127.0.0.1:{port}{path}",
        f"http://[::1]:{port}{path}",
        f"http://localhost:{port}{path}",
    ]


def ollama_base() -> str:
    """返回 Ollama 服务基址。"""
    cfg = config_module()
    if cfg is not None:
        return str(cfg.OLLAMA_BASE_URL).rstrip("/")
    return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


def ollama_running() -> bool:
    """检查 Ollama 是否在运行。"""
    return http_ok(f"{ollama_base()}/api/tags")


def ollama_models() -> list[str]:
    """返回 Ollama 已安装的模型名称列表。"""
    try:
        with urllib.request.urlopen(f"{ollama_base()}/api/tags", timeout=5) as resp:
            payload = json.loads(resp.read())
    except (
        urllib.error.URLError,
        OSError,
        ValueError,
        json.JSONDecodeError,
        AttributeError,
    ):
        return []
    return [m.get("name", "") for m in payload.get("models", []) if m.get("name")]


# 交互确认
def confirm(question: str, *, default: bool = False) -> bool:
    """交互式确认一个问题，非交互环境按默认值处理，Ctrl+C 或输入流结束视为否。

    Args:
        question: 向用户展示的确认问题。
        default: 非交互环境或用户直接回车时返回的默认值。
    """
    if not sys.stdin or not sys.stdin.isatty():
        info(f"{question} -> 非交互环境，按默认处理（{'是' if default else '否'}）")
        return default
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{question} {suffix} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not answer:
        return default
    return answer in {"y", "yes", "是"}


def human_seconds(seconds: float) -> str:
    """把秒数写成 `12.3s` 或 `4m05s` 形式。

    Args:
        seconds: 秒数。
    """
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}m{rest:02d}s"


# 数据库
def sqlite_path() -> Path:
    """返回当前生效的 SQLite 文件路径；不得硬编码 `data/db/library.db`，裸解释器下退回环境变量解析。"""
    cfg = config_module()
    if cfg is not None:
        return Path(cfg.sqlite_file_path())

    url = os.getenv("DATABASE_URL", "")
    if url.startswith("sqlite"):
        _, _, tail = url.partition(":///")
        if tail:
            return Path(tail.replace("\\", "/"))
    return DATA_DIR / "db" / "library.db"


def connect_sqlite(path: Path | None = None) -> sqlite3.Connection:
    """按项目约定打开原生 sqlite3 连接；本环境禁用系统临时目录，`PRAGMA temp_store=MEMORY` 不能省。

    Args:
        path: 库文件路径，None 时用 `sqlite_path()`。
    """
    con = sqlite3.connect(path or sqlite_path())
    con.execute("PRAGMA temp_store=MEMORY")
    return con


# 服务管理
class Service:
    """一个被脚本托管的子进程，退出时保证收干净。"""

    def __init__(self, name: str, proc: subprocess.Popen, log: Path | None = None):
        """初始化服务包装。

        Args:
            name: 服务名称。
            proc: 子进程对象。
            log: 日志文件路径。
        """
        self.name = name
        self.proc = proc
        self.log = log

    def stop(self) -> None:
        """先 terminate，超时再 kill。"""
        if self.proc.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # Windows 上 terminate() 不一定能杀掉 uvicorn 子进程，超时后必须 kill。
            with contextlib.suppress(ProcessLookupError):
                self.proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)


def start_backend(
    *,
    port: int | None = None,
    wait: float = 90.0,
    log_name: str = "init_backend.log",
    env_extra: dict[str, str] | None = None,
) -> Service | None:
    """启动后端并等待就绪。

    Args:
        port: 后端端口，None 表示使用配置或环境变量。
        wait: 等待就绪的最长秒数。
        log_name: 后端日志文件名。
        env_extra: 追加到子进程环境变量中的配置。

    Returns:
        启动成功时返回 `Service`；复用现有服务或启动失败时返回 None。
    """
    base = backend_base(port)
    if health_ready(f"{base}/api/v1/health/live"):
        warn(f"{base} 已经有服务在跑 —— 复用它，不再启动新的")
        return None

    log_dir = BACKEND / "log"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / log_name
    handle = log_path.open("w", encoding="utf-8", errors="replace", newline="")

    env = child_env(env_extra)
    if port is not None:
        env["PORT"] = str(port)
    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(
            [str(interpreter()), str(BACKEND / "run.py")],
            cwd=str(BACKEND),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    finally:
        handle.close()
    assert proc is not None

    service = Service("backend", proc, log_path)

    deadline = time.time() + wait
    while time.time() < deadline:
        if proc.poll() is not None:
            fail(f"后端启动即退出（退出码 {proc.returncode}），日志尾部：")
            _tail(log_path, 12)
            return None
        if health_ready(f"{base}/api/v1/health/live", timeout=1.5):
            ok(f"后端就绪：{base}")
            return service
        time.sleep(1.0)

    fail(f"后端 {wait:.0f} 秒内没有就绪，日志尾部：")
    _tail(log_path, 12)
    service.stop()
    return None


def _tail(path: Path, lines: int) -> None:
    """把日志尾部按行打印出来，每行截到 110 字符。"""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    for line in content[-lines:]:
        info(line[:110])


def wait_ready(
    service: Service,
    urls: list[str],
    *,
    label: str,
    timeout: float = 120.0,
) -> bool:
    """等待子进程服务就绪，每轮先检查进程是否已退出，避免进程死亡后仍空等超时。

    Args:
        service: 被等待的服务。
        urls: 用于探测就绪的候选 URL。
        label: 日志中显示的服务名称。
        timeout: 最长等待秒数。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if service.proc.poll() is not None:
            fail(f"{label}进程已退出（退出码 {service.proc.returncode}），日志尾部：")
            if service.log:
                _tail(service.log, 15)
            return False
        if any_http_ok(urls):
            return True
        time.sleep(1.0)
    fail(f"{label} {timeout:.0f} 秒内没有就绪，日志尾部：")
    if service.log:
        _tail(service.log, 15)
    return False


def _env_port() -> int | None:
    """从 `PORT` 环境变量读取端口，非法值返回 None。"""
    raw = os.getenv("PORT", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def backend_base(port: int | None = None) -> str:
    """返回后端地址，端口按显式参数、`PORT`、项目配置、默认 8000 取值，主机按配置、`HOST`、默认 127.0.0.1 取值。

    Args:
        port: 显式指定的端口。

    Returns:
        形如 `http://127.0.0.1:8000` 的地址。
    """
    cfg = config_module()
    if port is None:
        port = _env_port() or (int(cfg.PORT) if cfg is not None else 8000)
    host = str(cfg.HOST) if cfg is not None else os.getenv("HOST", "127.0.0.1")
    return f"http://{host}:{port}"


def admin_token(
    base: str | None = None,
    *,
    username: str | None = None,
    password: str | None = None,
) -> str | None:
    """以管理员身份登录并返回 Bearer token，默认凭据仅用于本地演示，可用环境变量覆盖。

    Args:
        base: 后端基址，默认为 `backend_base()`。
        username: 管理员用户名。
        password: 管理员密码。

    Returns:
        访问 token；登录失败返回 None。
    """
    username = username or os.getenv("ADMIN_USERNAME", "admin")
    password = password or os.getenv("ADMIN_PASSWORD", "123456")

    base = base or backend_base()
    payload = urllib.parse.urlencode({"username": username, "password": password}).encode()
    try:
        req = urllib.request.Request(f"{base}/api/v1/auth/login", data=payload)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read()).get("access_token")
    except (urllib.error.URLError, OSError, ValueError, KeyError, AttributeError) as exc:
        fail(f"管理员登录失败：{exc}")
        return None


def post_api(
    path: str,
    token: str,
    *,
    base: str | None = None,
    timeout: float = 1800.0,
) -> Any:
    """带管理员 token 调用一个 POST 端点。

    Args:
        path: API 路径。
        token: 鉴权用的 Bearer token（令牌）。
        base: 后端基址，默认为 `backend_base()`。
        timeout: 请求超时秒数。

    Returns:
        解析后的 JSON 响应；失败返回 None。
    """
    base = base or backend_base()
    try:
        req = urllib.request.Request(
            f"{base}{path}",
            data=b"",
            headers={"Authorization": f"Bearer {token}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        with contextlib.suppress(OSError):
            detail = exc.read().decode("utf-8", "replace")[:200]
        fail(f"POST {path} -> HTTP {exc.code} {detail}")
        return None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        fail(f"POST {path} 失败：{exc}")
        return None


def get_api(
    path: str,
    token: str | None = None,
    *,
    base: str | None = None,
    timeout: float = 60.0,
) -> Any:
    """GET 一个 API 端点。

    Args:
        path: API 路径。
        token: 可选的 Bearer token。
        base: 后端基址，默认为 `backend_base()`。
        timeout: 请求超时秒数。

    Returns:
        解析后的 JSON 响应；失败返回 None。
    """
    base = base or backend_base()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        req = urllib.request.Request(f"{base}{path}", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None

"""初始化与运维脚本共用 CLI 工具集"""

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


# 仓库与运行目录路径常量
BACKEND = Path(__file__).resolve().parent.parent.parent
ROOT = BACKEND.parent
VENV_PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
VENV_PYTHON_POSIX = BACKEND / ".venv" / "bin" / "python"
DATA_DIR = BACKEND / "data"


def venv_python() -> Path:
    """获取当前平台对应的虚拟环境解释器路径

    Returns:
        处理结果
    """
    return VENV_PYTHON if os.name == "nt" else VENV_PYTHON_POSIX


def interpreter() -> Path:
    """获取可用的 Python 解释器路径

    Returns:
        处理结果
    """
    path = venv_python()
    return path if path.exists() else Path(sys.executable)


# 惰性加载的 app.config 模块缓存
_config: types.ModuleType | None = None
_config_failed: bool = False


def config_module() -> types.ModuleType | None:
    """惰性加载 `app.config` 模块，依赖未就绪时告警并返回 None

    Returns:
        处理结果
    """
    global _config, _config_failed
    if _config is None and not _config_failed:
        try:
            if str(BACKEND) not in sys.path:
                sys.path.insert(0, str(BACKEND))
            from app import config as loaded

            _config = loaded
        except Exception as exc:
            warn(f"导入 app.config 失败，回退到环境变量：{exc}")
            _config_failed = True
    return _config


def setup_console() -> None:
    """配置标准输出与标准错误流编码为 UTF-8"""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")


# 全局步骤计数器
_STEP: dict[str, int] = {"n": 0}


# 控制台格式化输出函数
def title(text: str) -> None:
    """输出带分隔线的章节标题

    Args:
        text: 文本结果
    """
    print()
    print("=" * 72)
    print(f"  {text}")
    print("=" * 72)


def step(text: str) -> None:
    """输出递增序号的步骤标题

    Args:
        text: 文本结果
    """
    _STEP["n"] += 1
    print(f"\n[{_STEP['n']}] {text}")


def ok(text: str) -> None:
    """输出成功状态行

    Args:
        text: 文本结果
    """
    print(f"    [OK] {text}")


def info(text: str) -> None:
    """输出常规信息行

    Args:
        text: 文本结果
    """
    print(f"         {text}")


def warn(text: str) -> None:
    """输出告警状态行

    Args:
        text: 文本结果
    """
    print(f"    [!!] {text}")


def fail(text: str) -> None:
    """输出失败状态行

    Args:
        text: 文本结果
    """
    print(f"    [XX] {text}")


def skipped(text: str) -> None:
    """输出跳过状态行

    Args:
        text: 文本结果
    """
    print(f"    [--] {text}")


def _cell_text(cell: object) -> str:
    """将表格单元格文本转为单行字符串"""
    return str(cell).replace("\n", " ")


def table(headers: list[str], rows: list[list[str]], *, indent: str = "    ") -> None:
    """
    格式化打印等宽对齐文本表格

    Args:
        headers: 表头列名列表
        rows: 数据行二维列表
        indent: 表格前缀缩进空白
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
    """计算包含东亚宽字符的终端显示宽度

    Args:
        text: 文本结果

    Returns:
        整数结果
    """
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


# 子进程执行与环境构造
@dataclass
class Result:
    """子进程执行退出码与耗时记录"""

    code: int
    seconds: float

    @property
    def ok(self) -> bool:
        """判断子进程是否正常退出

        Returns:
            布尔结果
        """
        return self.code == 0


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """构造离线脚本子进程默认环境变量

    Args:
        extra: 额外覆盖的环境变量字典

    Returns:
        处理结果
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    # 默认关闭外网依赖确保数据脚本可离线执行
    env.setdefault("LLM_PROVIDER", "ollama")
    env.setdefault("SEARCH_PROVIDER", "none")
    # 禁止数据脚本启动时触发官网抓取与审核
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
    """同步执行子进程并统计耗时

    Args:
        args: 命令及参数序列
        cwd: 工作目录
        env: 环境变量字典

    Returns:
        处理结果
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
    """将项目内绝对路径缩写为相对路径展示"""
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
    """使用项目解释器执行指定 Python 脚本

    Args:
        script: 脚本路径（相对路径基于后端目录解析）
        *args: 命令行参数列表
        cwd: 工作目录
        env: 环境变量字典
        args: 文本结果

    Returns:
        处理结果
    """
    script_path = Path(script)
    if not script_path.is_absolute():
        script_path = BACKEND / script_path
    return run_script([interpreter(), script_path, *args], cwd=cwd, env=env)


# 运行环境与服务探测
def which(name: str) -> str | None:
    """在 PATH 中查找可执行文件

    Args:
        name: 可执行文件名

    Returns:
        处理结果
    """
    return shutil.which(name)


def node_version() -> tuple[int, ...] | None:
    """获取本机 Node.js 版本号三元组

    Returns:
        处理结果
    """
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
    """返回当前 Python 解释器版本号三元组

    Returns:
        处理结果
    """
    v = sys.version_info
    return (v.major, v.minor, v.micro)


def http_ok(url: str, timeout: float = 2.0) -> bool:
    """探测 HTTP 服务是否可达（2xx 与 4xx 均视为可达）

    Args:
        url: 目标探测 URL
        timeout: 请求超时秒数

    Returns:
        布尔结果
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 500
    except (urllib.error.URLError, OSError, ValueError):
        return False


def health_ready(url: str, timeout: float = 1.5) -> bool:
    """探测目标 URL 是否返回 HTTP 200 状态

    Args:
        url: 健康检查 URL
        timeout: 请求超时秒数

    Returns:
        布尔结果
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def any_http_ok(urls: list[str], timeout: float = 1.5) -> bool:
    """检测候选 URL 列表中是否存在可达地址

    Args:
        urls: 候选 URL 列表
        timeout: 单次探测超时秒数

    Returns:
        布尔结果
    """
    return any(http_ok(url, timeout=timeout) for url in urls)


def local_urls(port: int, path: str = "/") -> list[str]:
    """生成本机回环访问地址候选列表

    Args:
        port: 监听端口号
        path: 请求路径

    Returns:
        处理结果
    """
    return [
        f"http://127.0.0.1:{port}{path}",
        f"http://[::1]:{port}{path}",
        f"http://localhost:{port}{path}",
    ]


def ollama_base() -> str:
    """获取 Ollama 服务基础 URL

    Returns:
        文本结果
    """
    cfg = config_module()
    if cfg is not None:
        return str(cfg.OLLAMA_BASE_URL).rstrip("/")
    return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


def ollama_running() -> bool:
    """检测本地 Ollama 服务是否运行中

    Returns:
        布尔结果
    """
    return http_ok(f"{ollama_base()}/api/tags")


def ollama_models() -> list[str]:
    """获取本地 Ollama 已拉取模型名称列表

    Returns:
        处理结果
    """
    try:
        with urllib.request.urlopen(f"{ollama_base()}/api/tags", timeout=5) as resp:
            payload = json.loads(resp.read())
    except (
        urllib.error.URLError,
        OSError,
        ValueError,
        json.JSONDecodeError,
        AttributeError,
    ) as exc:
        warn(f"读取 Ollama 模型列表失败：{exc}")
        return []
    return [m.get("name", "") for m in payload.get("models", []) if m.get("name")]


# 交互确认与时间格式化
def confirm(question: str, *, default: bool = False) -> bool:
    """在终端交互式询问确认，非交互环境直接采用默认值

    Args:
        question: 提示问题文本
        default: 默认布尔返回值

    Returns:
        布尔结果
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
    """将秒数格式化为可读耗时字符串

    Args:
        seconds: 耗时秒数

    Returns:
        文本结果
    """
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}m{rest:02d}s"


# SQLite 连接辅助
def sqlite_path() -> Path:
    """获取当前配置生效的 SQLite 文件路径

    Returns:
        处理结果
    """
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
    """建立配置 `PRAGMA temp_store=MEMORY` 的原生 SQLite 连接

    Args:
        path: 数据库文件路径（None 时读取默认配置）

    Returns:
        处理结果
    """
    con = sqlite3.connect(path or sqlite_path())
    con.execute("PRAGMA temp_store=MEMORY")
    return con


# 托管子进程管理与 HTTP API 调用
class Service:
    """托管子进程生命周期包装"""

    def __init__(self, name: str, proc: subprocess.Popen, log: Path | None = None):
        """初始化托管服务对象

        Args:
            name: 服务名称
            proc: 子进程句柄
            log: 输出日志文件路径
        """
        self.name = name
        self.proc = proc
        self.log = log

    def stop(self) -> None:
        """终止托管子进程并在超时后强制结束"""
        if self.proc.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # Windows 下 terminate 可能无法结束子进程树，超时后执行 kill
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
    """启动后端服务进程并等待健康检查就绪

    Args:
        port: 监听端口覆盖值
        wait: 就绪等待超时秒数
        log_name: 进程日志文件名称
        env_extra: 追加环境变量字典

    Returns:
        成功启动时返回 `Service` 实例，复用已有实例或启动失败返回 None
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
    """打印日志文件的末尾若干行（单行截断至 110 字符）"""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        warn(f"读取日志文件失败：{exc}")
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
    """轮询等待托管子进程与对应服务端口就绪

    Args:
        service: 托管服务实例
        urls: 就绪探测 URL 列表
        label: 服务显示名称
        timeout: 等待超时秒数

    Returns:
        布尔结果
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
    """解析 `PORT` 环境变量为整数端口号"""
    raw = os.getenv("PORT", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def backend_base(port: int | None = None) -> str:
    """解析后端服务访问基础 URL

    Args:
        port: 显式指定端口号

    Returns:
        后端 HTTP 基础地址字符串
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
    """登录管理员账号并获取访问令牌

    Args:
        base: 后端基础地址
        username: 管理员用户名
        password: 管理员密码

    Returns:
        Bearer 访问令牌字符串，失败返回 None
    """
    username = username or os.getenv("ADMIN_USERNAME", "admin")
    password = password or os.getenv("ADMIN_PASSWORD", "123456")

    base = base or backend_base()
    payload = urllib.parse.urlencode({"username": username, "password": password}).encode()
    try:
        req = urllib.request.Request(f"{base}/api/v1/auth/login", data=payload)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read()).get("access_token")
    except (
        urllib.error.URLError,
        OSError,
        ValueError,
        KeyError,
        AttributeError,
    ) as exc:
        fail(f"管理员登录失败：{exc}")
        return None


def _request_api(
    method: str,
    path: str,
    token: str | None = None,
    *,
    base: str | None = None,
    timeout: float = 60.0,
) -> Any:
    """发送 HTTP 请求并解析 JSON 响应"""
    base = base or backend_base()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = b"" if method == "POST" else None
    try:
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        with contextlib.suppress(OSError):
            detail = exc.read().decode("utf-8", "replace")[:200]
        fail(f"{method} {path} -> HTTP {exc.code} {detail}")
        return None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        fail(f"{method} {path} 失败：{exc}")
        return None


def post_api(
    path: str,
    token: str,
    *,
    base: str | None = None,
    timeout: float = 1800.0,
) -> Any:
    """携带鉴权令牌发送 POST API 请求

    Args:
        path: API 相对路径
        token: Bearer 访问令牌
        base: 后端基础地址
        timeout: 请求超时秒数

    Returns:
        解析后的 JSON 对象，失败返回 None
    """
    return _request_api("POST", path, token, base=base, timeout=timeout)


def get_api(
    path: str,
    token: str | None = None,
    *,
    base: str | None = None,
    timeout: float = 60.0,
) -> Any:
    """发送 GET API 请求

    Args:
        path: API 相对路径
        token: 可选 Bearer 访问令牌
        base: 后端基础地址
        timeout: 请求超时秒数

    Returns:
        解析后的 JSON 对象，失败返回 None
    """
    return _request_api("GET", path, token, base=base, timeout=timeout)

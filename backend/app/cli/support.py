"""初始化 / 启动脚本的共用工具。

这个模块只做四件事：把话说清楚、把子进程跑对、把环境探明白、把数据库接上。

## 为什么 `app.config` 只能惰性导入

`start.py` 要在**还没有虚拟环境**的时候就跑起来（它的工作之一就是创建虚拟环境）。
裸解释器里可能没有 `python-dotenv`，而 `app.config` 在 import 时就会加载 `.env` ——
模块级导入会让「一键启动」在第一步就 `ModuleNotFoundError`。
所以这里统一走 :func:`config_module`，拿不到就退回环境变量与默认值。

## 控制台输出为什么坚持用 ASCII 记号

本机控制台代码页是 GBK。中文本身多数能显示，但 `✓` `✗` `→` 这类符号会直接抛
`UnicodeEncodeError` —— 一个「跑初始化脚本时在最后一步崩掉」的失败，看起来像数据问题，
实际只是打印了一个对勾。所以记号一律用 `[OK]` `[!!]` `[XX]` `[--]` `->`，中文说明照常写。

## 子进程为什么必须显式设 `PYTHONIOENCODING`

子进程默认按控制台代码页编码输出。数据脚本里到处是中文（书名、学者名、地名），
一旦走到 `print` 就会在**子进程**里抛编码错，而父进程只看到退出码非 0 ——
错误信息还会被 GBK 解码成乱码，等于没有信息。
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------

#: `backend/` —— 本文件在 `backend/app/cli/` 下
BACKEND = Path(__file__).resolve().parent.parent.parent
#: 仓库根目录
ROOT = BACKEND.parent
VENV_PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
VENV_PYTHON_POSIX = BACKEND / ".venv" / "bin" / "python"
DATA_DIR = BACKEND / "data"


def venv_python() -> Path:
    """当前平台下虚拟解释器的路径（还不一定存在）。"""
    return VENV_PYTHON if os.name == "nt" else VENV_PYTHON_POSIX


def interpreter() -> Path:
    """该用哪个解释器跑数据脚本。

    优先虚拟环境；没有就退回当前解释器，并让调用方去提示用户 ——
    `.venv/pyvenv.cfg` 是 `include-system-site-packages = false`，
    用系统解释器会直接 `ModuleNotFoundError: No module named 'dotenv'`。
    """
    path = venv_python()
    return path if path.exists() else Path(sys.executable)


# ---------------------------------------------------------------------------
# 配置（惰性）
# ---------------------------------------------------------------------------

_config = None
_config_failed = False


def config_module():
    """尝试导入 `app.config`；不可用（裸解释器缺依赖）时返回 None。

    结果会被缓存，包括失败 —— 脚本里有几十处调用，不该反复重试一个
    注定失败的导入。
    """
    global _config, _config_failed
    if _config is None and not _config_failed:
        try:
            if str(BACKEND) not in sys.path:
                sys.path.insert(0, str(BACKEND))
            from app import config as loaded

            _config = loaded
        except Exception:
            _config_failed = True
    return _config


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------


def setup_console() -> None:
    """尽量让控制台能打印中文。

    失败也不报错 —— 打印编码是锦上添花，不该成为脚本跑不起来的原因。
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]


_STEP = {"n": 0}


def title(text: str) -> None:
    print()
    print("=" * 72)
    print(f"  {text}")
    print("=" * 72)


def step(text: str) -> None:
    _STEP["n"] += 1
    print(f"\n[{_STEP['n']}] {text}")


def reset_steps() -> None:
    _STEP["n"] = 0


def ok(text: str) -> None:
    print(f"    [OK] {text}")


def info(text: str) -> None:
    print(f"         {text}")


def warn(text: str) -> None:
    print(f"    [!!] {text}")


def fail(text: str) -> None:
    print(f"    [XX] {text}")


def skipped(text: str) -> None:
    print(f"    [--] {text}")


def table(headers: list[str], rows: list[list[str]], *, indent: str = "    ") -> None:
    """打印一张等宽对齐的表格。

    各脚本原先手写 `print(f"    {'x':<12}...")` 六遍，列宽互不相同。宽度按内容算，
    中文按两个字符宽处理（否则中文列会参差不齐）。
    """
    widths = [display_width(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], display_width(str(cell)))
    for cells in (headers, None, *rows):
        if cells is None:
            print(indent + "  ".join("-" * w for w in widths))
            continue
        parts = [
            str(cell) + " " * (widths[i] - display_width(str(cell)))
            for i, cell in enumerate(cells)
            if i < len(widths)
        ]
        print(indent + "  ".join(parts).rstrip())


def display_width(text: str) -> int:
    """按终端显示宽度计算（East Asian Wide/Fullwidth 记 2）。"""
    import unicodedata

    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


# ---------------------------------------------------------------------------
# 子进程
# ---------------------------------------------------------------------------


@dataclass
class Result:
    code: int
    seconds: float

    @property
    def ok(self) -> bool:
        return self.code == 0


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """子进程的环境变量。

    `PYTHONIOENCODING=utf-8` 是必须的：数据脚本大量打印中文，
    默认按控制台代码页编码时会在子进程里抛 `UnicodeEncodeError`，
    而父进程只看到退出码，错误信息还被解码成乱码。
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    # 让脚本不需要 Ollama 也能跑完数据初始化；需要时由调用方覆盖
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
    quiet: bool = False,
) -> Result:
    """运行一个子进程并**实时**转发它的输出。

    实时转发很重要：`import_lib_data.py` 要跑几分钟，全部缓冲到结束才显示的话，
    用户会以为脚本卡死了。
    """
    cmd = [str(a) for a in args]
    if not quiet:
        info("$ " + " ".join(_short(c) for c in cmd))

    started = time.time()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd or BACKEND),
            env=env or child_env(),
            stdout=None if not quiet else subprocess.PIPE,
            stderr=None if not quiet else subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        proc.wait()
        return Result(code=proc.returncode or 0, seconds=time.time() - started)
    except FileNotFoundError as exc:
        fail(f"找不到可执行文件：{exc}")
        return Result(code=127, seconds=time.time() - started)
    except KeyboardInterrupt:
        raise


def _short(path: str) -> str:
    """把命令行里的长路径缩短，便于阅读。"""
    for base in (str(BACKEND), str(ROOT)):
        if path.startswith(base):
            return "." + path[len(base) :]
    return path


def run_python(
    script: str | Path,
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> Result:
    """用项目解释器跑一个 Python 脚本。"""
    script_path = Path(script)
    if not script_path.is_absolute():
        script_path = BACKEND / script_path
    return run_script([interpreter(), script_path, *args], cwd=cwd, env=env)


# ---------------------------------------------------------------------------
# 环境探测
# ---------------------------------------------------------------------------


def which(name: str) -> str | None:
    return shutil.which(name)


def node_version() -> tuple[int, ...] | None:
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
    v = sys.version_info
    return (v.major, v.minor, v.micro)


def http_ok(url: str, timeout: float = 2.0) -> bool:
    """探测一个 HTTP 端点是否可用（用于 Ollama / 后端 / 前端）。"""
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        # 有响应就算活着（401/404 都说明进程在）
        return 200 <= exc.code < 500
    except (urllib.error.URLError, OSError, ValueError):
        return False


def any_http_ok(urls: list[str], timeout: float = 1.5) -> bool:
    """任一地址有响应就算活着。

    **不能只试 127.0.0.1。** Vite 绑 `localhost` 时在本机会解析到 IPv6 的 `::1`，
    只试 IPv4 会一直等不到 —— 前端明明跑着，脚本却报「没就绪」。
    """
    return any(http_ok(url, timeout=timeout) for url in urls)


def local_urls(port: int, path: str = "/") -> list[str]:
    """本机访问某个端口的三个候选地址，解析顺序因机器而异，所以逐个试。"""
    return [
        f"http://127.0.0.1:{port}{path}",
        f"http://[::1]:{port}{path}",
        f"http://localhost:{port}{path}",
    ]


def ollama_base() -> str:
    cfg = config_module()
    if cfg is not None:
        return str(cfg.OLLAMA_BASE_URL).rstrip("/")
    return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


def ollama_running() -> bool:
    return http_ok(f"{ollama_base()}/api/tags")


def ollama_models() -> list[str]:
    """Ollama 里已有的模型名。探测失败返回空列表（不是报错）。"""
    import json
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"{ollama_base()}/api/tags", timeout=5) as resp:
            payload = json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return []
    return [m.get("name", "") for m in payload.get("models", []) if m.get("name")]


# ---------------------------------------------------------------------------
# 提问
# ---------------------------------------------------------------------------


def confirm(question: str, *, default: bool = False) -> bool:
    """交互确认。非交互环境（CI / 管道）下直接返回 default。"""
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
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}m{rest:02d}s"


# ---------------------------------------------------------------------------
# 数据库
# ---------------------------------------------------------------------------


def sqlite_path() -> Path:
    """当前生效的 SQLite 文件路径。

    **不要直接拼 `data/library.db`。** 引擎读的是 `DATABASE_URL`，
    它可以被环境变量覆盖（测试、临时库、另一份数据集）。硬编码路径的自检
    会在被覆盖时去核对另一个文件，然后照样报「全部达标」——
    这比没有自检更糟，因为它让人以为验证过了。

    唯一事实源是 `app.config.sqlite_file_path()`；这里只做包装，并在
    裸解释器下退回环境变量。
    """
    cfg = config_module()
    if cfg is not None:
        return Path(cfg.sqlite_file_path())

    url = os.getenv("DATABASE_URL", "")
    if url.startswith("sqlite"):
        _, _, tail = url.partition(":///")
        if tail:
            return Path(tail.replace("\\", "/"))
    return DATA_DIR / "library.db"


def connect_sqlite(path: Path | None = None) -> sqlite3.Connection:
    """按项目约定打开一个原生 sqlite3 连接。

    `PRAGMA temp_store=MEMORY` 不能省：本环境禁用系统临时目录，
    缺了它，大表 `GROUP BY` / 大批量插入事务会报 `unable to open database file` ——
    错误信息指向数据库文件，真实原因却在临时存储。
    """
    con = sqlite3.connect(path or sqlite_path())
    con.execute("PRAGMA temp_store=MEMORY")
    return con


# ---------------------------------------------------------------------------
# 服务管理
# ---------------------------------------------------------------------------
#
# 向量索引走 API 而不是直接在进程里调服务函数，理由有两条：
#   1. 那是**用户点按钮时走的同一条路径**（`POST /knowledge/reindex-all` 等），
#      在进程里复刻一遍等于维护第二份实现，两边迟早不一致；
#   2. 顺带证明了「后端带着这批新数据能起来」—— 这本来是最容易在演示现场
#      才发现的问题（模型没装、端口被占、迁移没跑）。


class Service:
    """一个被脚本托管的子进程，退出时保证收干净。"""

    def __init__(self, name: str, proc: subprocess.Popen, log: Path | None = None):
        self.name = name
        self.proc = proc
        self.log = log

    def stop(self) -> None:
        if self.proc.poll() is not None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # Windows 上 terminate() 对 uvicorn 的子进程不一定够 ——
            # 实测 `Stop-Job` 杀不掉它，端口会继续被占着。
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
    """启动后端并等它就绪。就绪返回 Service，失败返回 None（已打印原因）。

    `log_name` 让 `start.py` 与 `init_demo.py` 各自保留原有的日志文件名。
    """
    base = backend_base(port)
    if http_ok(f"{base}/docs", timeout=1.5):
        warn(f"{base} 已经有服务在跑 —— 复用它，不再启动新的")
        return None

    log_dir = BACKEND / "log"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / log_name
    handle = log_path.open("w", encoding="utf-8", errors="replace", newline="")

    env = child_env(env_extra)
    if port is not None:
        env["PORT"] = str(port)
    proc = subprocess.Popen(
        [str(interpreter()), str(BACKEND / "run.py")],
        cwd=str(BACKEND),
        env=env,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    service = Service("backend", proc, log_path)

    deadline = time.time() + wait
    while time.time() < deadline:
        if proc.poll() is not None:
            fail(f"后端启动即退出（退出码 {proc.returncode}），日志尾部：")
            _tail(log_path, 12)
            return None
        if http_ok(f"{base}/docs", timeout=1.5):
            ok(f"后端就绪：{base}")
            return service
        time.sleep(1.0)

    fail(f"后端 {wait:.0f} 秒内没有就绪，日志尾部：")
    _tail(log_path, 12)
    service.stop()
    return None


def _tail(path: Path, lines: int) -> None:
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
    """等一个子进程服务就绪。

    每一轮都先看进程是否已经退出：进程死了再等满超时只是在浪费演示现场的时间。
    有 deadline，不会无限等。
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


def backend_base(port: int | None = None) -> str:
    """后端地址。优先显式端口，其次项目配置，再次环境变量，最后默认值。"""
    cfg = config_module()
    if port is None:
        env_port = int(os.getenv("PORT", "0")) or None
        port = env_port or (int(cfg.PORT) if cfg is not None else 8000)
    host = str(cfg.HOST) if cfg is not None else os.getenv("HOST", "127.0.0.1")
    return f"http://{host}:{port}"


def admin_token(base: str | None = None, *, username: str = "admin", password: str = "123456") -> str | None:
    """以管理员身份登录，返回 Bearer token。失败返回 None。"""
    import json
    import urllib.error
    import urllib.parse
    import urllib.request

    base = base or backend_base()
    payload = urllib.parse.urlencode({"username": username, "password": password}).encode()
    try:
        req = urllib.request.Request(f"{base}/api/v1/auth/login", data=payload)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read()).get("access_token")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        fail(f"管理员登录失败：{exc}")
        return None


def post_api(path: str, token: str, *, base: str | None = None, timeout: float = 1800.0) -> dict | None:
    """带管理员 token 调一个 POST 接口。失败返回 None（已打印原因）。"""
    import json
    import urllib.error
    import urllib.request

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


def get_api(path: str, token: str | None = None, *, base: str | None = None, timeout: float = 60.0):
    """GET 一个接口。失败返回 None。"""
    import json
    import urllib.error
    import urllib.request

    base = base or backend_base()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        req = urllib.request.Request(f"{base}{path}", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None

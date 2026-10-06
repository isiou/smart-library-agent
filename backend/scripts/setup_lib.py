"""初始化 / 启动脚本的共用工具。

这个模块只做三件事：把话说清楚、把子进程跑对、把环境探明白。

## 控制台输出为什么坚持用 ASCII 记号

本机控制台代码页是 GBK（见 AGENTS.md「本机环境」）。中文本身多数能显示，
但 `✓` `✗` `→` 这类符号会直接抛 `UnicodeEncodeError` —— 一个「跑初始化脚本时
在最后一步崩掉」的失败，看起来像数据问题，实际只是打印了一个对勾。
所以记号一律用 `[OK]` `[!!]` `->`，中文说明照常写。

## 子进程为什么必须显式设 `PYTHONIOENCODING`

子进程默认按控制台代码页编码输出。数据脚本里到处是中文（书名、学者名、地名），
一旦走到 `print` 就会在**子进程**里抛编码错，而父进程只看到退出码非 0 ——
错误信息还会被 GBK 解码成乱码，等于没有信息。
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------

#: `backend/` —— 本文件在 `backend/scripts/` 下
BACKEND = Path(__file__).resolve().parent.parent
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


def ollama_base() -> str:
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
            # 实测 `Stop-Job` 杀不掉它，端口会继续被占着（见 AGENTS.md）。
            self.proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)


def start_backend(*, port: int | None = None, wait: float = 90.0) -> Service | None:
    """启动后端并等它就绪。就绪返回 Service，失败返回 None（已打印原因）。"""

    base = backend_base(port)
    if http_ok(f"{base}/docs", timeout=1.5):
        warn(f"{base} 已经有服务在跑 —— 复用它，不再启动新的")
        return None

    log_dir = BACKEND / "log"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / "init_backend.log"
    handle = log_path.open("w", encoding="utf-8", errors="replace", newline="")

    proc = subprocess.Popen(
        [str(interpreter()), str(BACKEND / "run.py")],
        cwd=str(BACKEND),
        env=child_env(),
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


def sqlite_path() -> Path:
    """当前生效的 SQLite 文件路径。

    **不要直接拼 `data/library.db`。** 引擎读的是 `DATABASE_URL`，
    它可以被环境变量覆盖（测试、临时库、另一份数据集）。硬编码路径的自检
    会在被覆盖时去核对另一个文件，然后照样报「全部达标」——
    这比没有自检更糟，因为它让人以为验证过了。
    """
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("sqlite"):
        # sqlite+aiosqlite:///D:/path/to/library.db  /  sqlite:////abs/path
        _, _, tail = url.partition(":///")
        if tail:
            candidate = Path(tail.replace("\\", "/"))
            if candidate.exists() or candidate.parent.exists():
                return candidate

    try:
        sys.path.insert(0, str(BACKEND))
        from app.config import SQLITE_DB_PATH

        return Path(SQLITE_DB_PATH)
    except Exception:
        return DATA_DIR / "library.db"


def backend_base(port: int | None = None) -> str:
    """后端地址。优先读项目配置，其次环境变量，最后默认值。"""
    if port is None:
        port = int(os.getenv("PORT", "0")) or None
    if port is None:
        try:
            sys.path.insert(0, str(BACKEND))
            from app.config import PORT as CONFIG_PORT

            port = int(CONFIG_PORT)
        except Exception:
            port = 8000
    host = os.getenv("HOST", "127.0.0.1")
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

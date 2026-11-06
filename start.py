"""一键启动：检查环境 -> 装依赖 -> 建数据 -> 起前后端。

新机器上跑起这个项目原本要做六七件事，而且顺序与跳过条件都要自己判断：建虚拟环境
并装 Python 依赖、装前端依赖、确认 Ollama 与模型就位、初始化数据库（示例数据 +
演示语料 + 开放数据）、建向量索引、起前后端。

最容易被漏掉的是建向量索引：导入只写 SQLite 行，索引不会自动建立，而漏掉之后
语义检索一条都搜不到，却没有任何报错。本脚本把它和其余步骤一起做掉，最后打印
可访问的地址与演示账号。

用法：

- python start.py                 全流程；已就绪的步骤自动跳过
- python start.py --reset         强制重建数据（幂等，不会碰真实数据）
- python start.py --full          数据用完整档（含约 410 万行真实开放数据）
- python start.py --no-install    不检查依赖（快，适合已经装好的机器）
- python start.py --backend-only  只起后端
- python start.py --check         只跑提交前守卫（pytest / ruff / 文档计数 / 前端 verify+build），
                                  失败即非零退出

Ctrl+C 会同时停掉前后端。

这个脚本不做的事：不修改任何源码，也不碰 .env（缺少配置时只提示该配什么）；
不碰 git；不删数据 —— --reset 走的也是各脚本自己的重置逻辑，按 demo: / demo_ 标记删除。
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from backend.app.cli import support as L


ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

sys.path.insert(0, str(BACKEND))


FRONTEND_DEFAULT_PORT = 5173


def docs_enabled() -> bool:
    """与后端 `ENABLE_API_DOCS` 同一语义；start.py 先于虚拟环境运行，只读进程环境。"""
    return os.getenv("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes", "on")


# 环境


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="一键启动（检查环境 -> 装依赖 -> 建数据 -> 起前后端）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--reset", action="store_true", help="强制重建演示数据（幂等，不碰真实数据）"
    )
    parser.add_argument(
        "--full", action="store_true", help="数据用完整档（含真实开放数据）"
    )
    parser.add_argument("--no-install", action="store_true", help="跳过依赖安装检查")
    parser.add_argument("--backend-only", action="store_true", help="只起后端")
    parser.add_argument("--frontend-only", action="store_true", help="只起前端")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只跑提交前守卫（测试 / lint / 文档 / 前端构建）",
    )
    parser.add_argument("--port", type=int, default=None, help="后端端口（默认读配置）")
    return parser.parse_args()


def check_environment(args: argparse.Namespace) -> bool:
    """只报告，不阻断 —— 缺什么由对应的步骤明确说出来。"""
    L.title("环境检查")
    fatal = False

    py = L.python_version()
    if py >= (3, 12):
        L.ok(f"Python {py[0]}.{py[1]}.{py[2]}")
    else:
        L.fail(f"Python {py[0]}.{py[1]} 太低，本项目要求 3.12+（pyproject 里写死的）")
        fatal = True

    node = L.node_version()
    if node:
        if node >= (20, 19):
            L.ok(f"Node {'.'.join(str(p) for p in node)}")
        else:
            # Vite 8 要求 20.19+ / 22.12+，低于此版本会在启动时才报错
            L.fail(
                f"Node {'.'.join(str(p) for p in node)} 太低，Vite 需要 20.19+ 或 22.12+"
            )
            fatal = True
    else:
        L.fail("找不到 node —— 前端起不来")
        fatal = True

    npm = shutil.which("npm")
    if npm:
        L.ok(f"npm：{npm}")
    else:
        L.fail("找不到 npm")
        fatal = True

    if L.ollama_running():
        models = L.ollama_models()
        L.ok(f"Ollama 在跑，已有模型 {len(models)} 个")
        # bge-reranker-v2-m3 是 HuggingFace CrossEncoder，不是 Ollama 模型；
        # 它不会出现在 /api/tags 里，不能并进这一步检查。
        missing = [m for m in ("bge-m3",) if not any(m in x for x in models)]
        if missing:
            L.warn(f"缺模型：{', '.join(missing)} —— 语义检索会降级")
    else:
        # 不致命：数据能建，只是语义检索用不了
        L.warn(f"Ollama 没在跑（{L.ollama_base()}）")
        L.info("聊天与向量检索需要它。装了之后跑：ollama serve")

    print()
    L.info(f"仓库：{ROOT}")
    L.info(f"后端：{L.backend_base(args.port)}")
    return not fatal


# 依赖


def marker(path: Path) -> Path:
    """进度标记文件。放在各自目录下，不进版本库也没关系。"""
    return path / ".start_installed"


def ensure_backend_deps() -> bool:
    L.step("后端依赖")
    venv = L.venv_python()

    recreated = not venv.exists()
    if recreated:
        L.info(f"创建虚拟环境：{venv.parent.parent}")
        result = L.run_script([sys.executable, "-m", "venv", str(BACKEND / ".venv")])
        if not result.ok:
            L.fail("虚拟环境创建失败")
            return False
        L.ok("虚拟环境已创建")
    else:
        L.ok("虚拟环境已存在")

    requirements = BACKEND / "requirements.txt"
    constraints = BACKEND / "constraints.txt"
    if not requirements.exists():
        L.fail(f"找不到 {requirements}")
        return False

    # 用一个标记文件跳过重复安装 —— `pip install` 每次都要解析全部依赖，
    # 在演示现场等它一分钟毫无意义。依赖或约束变了就重装。
    stamp = marker(BACKEND)
    constraint_mtime = constraints.stat().st_mtime_ns if constraints.exists() else 0
    fingerprint = f"{requirements.stat().st_mtime_ns}:{constraint_mtime}"
    if (
        not recreated
        and stamp.exists()
        and stamp.read_text(encoding="utf-8").strip() == fingerprint
    ):
        L.skipped(
            "依赖未变化，跳过 pip install（删掉 backend/.start_installed 可强制重装）"
        )
        return True

    command = [venv, "-m", "pip", "install", "-q", "-r", str(requirements)]
    if constraints.exists():
        command.extend(["-c", str(constraints)])
    result = L.run_script(command)
    if not result.ok:
        L.fail("pip install 失败")
        return False
    stamp.write_text(fingerprint, encoding="utf-8", newline="")
    L.ok(f"依赖已安装（{L.human_seconds(result.seconds)}）")
    return True


def ensure_frontend_deps() -> bool:
    L.step("前端依赖")
    node_modules = FRONTEND / "node_modules"
    lock = FRONTEND / "package-lock.json"
    npm = shutil.which("npm")
    if not npm:
        L.fail("找不到 npm")
        return False

    stamp = marker(FRONTEND)
    fingerprint = str(lock.stat().st_mtime_ns) if lock.exists() else "nolock"

    if (
        node_modules.exists()
        and stamp.exists()
        and stamp.read_text(encoding="utf-8").strip() == fingerprint
    ):
        L.skipped("依赖未变化，跳过 npm ci")
        return True

    L.info("npm ci（按锁文件安装，与 CI 同一套版本）")
    # **必须加 --allow-remote=all**：npm 12 的 allow-remote 默认是 none，
    # 而本仓库锁文件里的 resolved 指向 registry.npmmirror.com，与配置的 registry
    # 不同源，不加会被拒（EALLOWREMOTE）。见 AGENTS.md。
    result = L.run_script(
        [npm, "ci", "--allow-remote=all"],
        cwd=FRONTEND,
    )
    if not result.ok:
        L.fail("npm ci 失败")
        L.info("若报 EALLOWREMOTE，确认命令里带了 --allow-remote=all")
        return False

    stamp.write_text(fingerprint, encoding="utf-8", newline="")
    L.ok(f"依赖已安装（{L.human_seconds(result.seconds)}）")
    return True


# 数据


def ensure_data(args: argparse.Namespace) -> bool:
    L.step("演示数据")
    db_path = L.sqlite_path()

    if db_path.exists() and not args.reset:
        # 库在，还要确认它真的有东西 —— 一个建好但空着的库比没有库更难排查
        import sqlite3

        try:
            con = L.connect_sqlite(db_path)
            users = con.execute("select count(*) from users").fetchone()[0]
            specials = con.execute(
                "select count(*) from special_collection_items"
            ).fetchone()[0]
            books = con.execute("select count(*) from books").fetchone()[0]
            scholars = con.execute(
                "select count(*) from special_collection_items where source_url like 'libdata:scholar:%'"
            ).fetchone()[0]
            demand_insights = con.execute(
                "select count(*) from collection_insights where kind in ('category_gap', 'borrowed_hot')"
            ).fetchone()[0]
            space_counts = [
                con.execute(f'select count(*) from "{table}"').fetchone()[0]
                for table in (
                    "seat_reservations",
                    "study_room_reservations",
                    "gate_accesses",
                    "gate_visit_counts",
                    "exam_prep_registrations",
                )
            ]
            con.close()
        except sqlite3.Error as exc:
            L.warn(f"数据库存在但读不了（{exc}），将重新初始化")
            users = specials = books = scholars = demand_insights = 0
            space_counts = [0] * 5

        space_minimums = (45_000, 15_000, 150_000, 36_000, 16_000)
        space_data_ready = all(
            actual >= minimum
            for actual, minimum in zip(space_counts, space_minimums, strict=True)
        )
        full_data_ready = (
            books >= 400_000
            and scholars >= 10_000
            and demand_insights >= 1
            and space_data_ready
        )
        if users and specials and (not args.full or full_data_ready):
            L.ok(f"数据库已就绪（{db_path.name}：{users} 个用户、{specials} 条特藏）")
            L.info("要重建请加 --reset")
            return True

        if users and specials and args.full and not full_data_ready:
            L.info(
                "当前是轻量档数据库，将补导完整开放数据；已有演示与真实数据不会被重置。"
            )

        if args.full and users and specials:
            L.info("数据库已存在，继续补全演示与开放数据。")
        else:
            L.warn("数据库存在但内容不完整，将运行幂等初始化流程")

    argv = ["--yes"]
    if args.full:
        argv.append("--full")
    if args.reset:
        argv.append("--reset")

    result = L.run_python("scripts/init_demo.py", *argv)
    if not result.ok:
        L.fail("数据初始化失败 —— 上面有失败项")
        return False
    L.ok(f"数据已就绪（{L.human_seconds(result.seconds)}）")
    return True


# 服务


def start_frontend() -> L.Service | None:
    if L.any_http_ok(L.local_urls(FRONTEND_DEFAULT_PORT)):
        L.warn(f"端口 {FRONTEND_DEFAULT_PORT} 上已经有前端在跑，不再启动新的")
        return None

    npm = shutil.which("npm")
    if not npm:
        L.fail("找不到 npm")
        return None

    log_dir = FRONTEND / "log"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / "start_frontend.log"
    handle = log_path.open("w", encoding="utf-8", errors="replace", newline="")

    # `--host 127.0.0.1`：Vite 默认绑 `localhost`，而本机 localhost 解析到 IPv6 的
    # `::1` —— 地址不确定，脚本只能盲等。实测就卡在这里：前端明明跑着，
    # 检查 `127.0.0.1:5173` 却一直连不上，白等 180 秒后报「没就绪」。
    # 显式指定 IPv4；不带值的 `--host` 会监听所有网卡，那是不必要的暴露。
    proc = subprocess.Popen(
        [npm, "run", "dev", "--", "--host", "127.0.0.1"],
        cwd=str(FRONTEND),
        env=dict(os.environ),
        stdout=handle,
        stderr=subprocess.STDOUT,
        shell=(os.name == "nt"),  # npm 在 Windows 上是 .cmd，需要 shell
    )
    return L.Service("frontend", proc, log_path)


# 主流程


def run_checks() -> bool:
    """按 AGENTS.md §9 的提交前清单逐条跑守卫。任何一步失败即停。

    仓库没有 CI，而这些守卫都曾被人忘记跑过（`ruff check` 与 `ruff format` 一度
    同时是红的）。把清单收成一条命令，是让「跑一遍」比「不跑」更省事的唯一办法。
    """
    venv = L.venv_python()
    npm = shutil.which("npm")
    if not venv.exists():
        L.fail(f"找不到虚拟环境解释器：{venv}（先跑一次 python start.py）")
        return False
    if not npm:
        L.fail("找不到 npm")
        return False

    checks: list[tuple[str, list[str | Path], Path, dict[str, str] | None]] = [
        ("后端 ruff check", [venv, "-m", "ruff", "check"], BACKEND, None),
        ("后端 ruff format", [venv, "-m", "ruff", "format", "--check"], BACKEND, None),
        (
            "后端 pytest",
            [venv, "-m", "pytest", "-q"],
            BACKEND,
            # Fetch 没有 SEARCH_PROVIDER 门控：显式关掉，避免本机有 Key 时误产生费用。
            L.child_env({"DEEPSEEK_FETCH_ENABLED": "0"}),
        ),
        ("文档计数", [venv, "scripts/check_docs.py"], BACKEND, None),
        ("前端格式", [npm, "run", "format:check"], FRONTEND, None),
        ("前端守卫", [npm, "run", "verify"], FRONTEND, None),
        ("前端构建", [npm, "run", "build"], FRONTEND, None),
    ]

    for label, command, cwd, env in checks:
        L.step(label)
        result = L.run_script(command, cwd=cwd, env=env)
        if not result.ok:
            L.fail(f"{label} 未通过（退出码 {result.code}）")
            return False
        L.ok(f"{label} 通过（{result.seconds:.1f}s）")

    L.ok("全部守卫通过")
    return True


def main() -> int:
    L.setup_console()
    args = parse_args()

    # `--check` 只依赖虚拟环境与 npm，不要求 Ollama 在跑，所以放在环境检查之前。
    if args.check:
        L.title("提交前守卫")
        return 0 if run_checks() else 1

    L.title("AI 图书馆 · 一键启动")
    if not check_environment(args):
        L.fail("环境检查未通过，先解决上面标 [XX] 的问题")
        return 1

    services: list[L.Service] = []
    try:
        if not args.no_install:
            if not args.frontend_only and not ensure_backend_deps():
                return 1
            if not args.backend_only and not ensure_frontend_deps():
                return 1
        else:
            L.step("依赖")
            L.skipped("--no-install")

        if not args.frontend_only and not ensure_data(args):
            return 1

        L.step("启动服务")
        backend_base = L.backend_base(args.port)
        if not args.frontend_only:
            backend = L.start_backend(port=args.port, log_name="start_backend.log")
            if backend:
                services.append(backend)
                # `/health/live` 永远可用；`/docs` 默认关闭时是 404，不能当就绪探针。
                if not L.wait_ready(backend, [f"{backend_base}/health/live"], label="后端"):
                    return 1
                L.ok(f"后端就绪：{backend_base}")

        frontend_url = f"http://127.0.0.1:{FRONTEND_DEFAULT_PORT}/"
        if not args.backend_only:
            frontend = start_frontend()
            if frontend:
                services.append(frontend)
                if not L.wait_ready(
                    frontend,
                    L.local_urls(FRONTEND_DEFAULT_PORT),
                    label="前端",
                    timeout=180,
                ):
                    return 1
                L.ok(f"前端就绪：{frontend_url}")

        report(backend_base, args)

        if not services:
            # 两个服务都已经在跑（复用了既有的），前台等待没有意义
            L.info("没有需要托管的新进程，退出。")
            return 0

        # 前台等待，Ctrl+C 退出。这是全脚本唯一的常驻循环，受子进程存活约束。
        while True:
            for service in services:
                if service.proc.poll() is not None:
                    L.fail(
                        f"{service.name} 进程退出了（退出码 {service.proc.returncode}）"
                    )
                    return 1
            time.sleep(1.0)

    except KeyboardInterrupt:
        print()
        L.info("收到 Ctrl+C，正在停止服务…")
        return 0
    finally:
        for service in services:
            service.stop()
        if services:
            L.ok("服务已停止")


def report(backend_base: str, args: argparse.Namespace) -> None:
    L.title("已启动")
    print()
    if not args.backend_only:
        L.info(f"  前端  http://127.0.0.1:{FRONTEND_DEFAULT_PORT}/")
    if not args.frontend_only:
        if docs_enabled():
            L.info(f"  接口文档  {backend_base}/docs")
        else:
            L.info("  接口文档  默认关闭；需要时设 ENABLE_API_DOCS=true 后重启后端")
    print()
    L.info("演示账号（密码都是 123456）：")
    L.info("  admin        管理员 —— 能看到「建立向量索引」「重新抽取关系」等按钮")
    L.info("  demo_*       虚拟学生 —— 与馆藏、借阅、社群、空间数据关联")
    print()
    L.info("建议按这个顺序看：")
    L.info("  1. 智能问答      —— 问「帮我找几本闽南文化的书」，看工具调用与引用")
    L.info("  2. 特藏数字人文  —— 搜「厦门大学嘉庚学院」，看图谱与原文依据")
    L.info("  3. 空间分析      —— 座位/门禁的分布结论")
    L.info("  4. 活动中心 · 阅读推广 · 兴趣社群")
    print()
    L.info("日志：backend/log/start_backend.log   frontend/log/start_frontend.log")
    L.info("按 Ctrl+C 停止。")


if __name__ == "__main__":
    # Windows 上让子进程也能收到 Ctrl+C
    if os.name == "nt":
        signal.signal(signal.SIGINT, signal.default_int_handler)
    sys.exit(main())

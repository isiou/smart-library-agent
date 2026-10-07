"""从 0 到 1 初始化演示数据 —— 一条命令把每个功能都填满。

## 它解决什么问题

演示这个项目原本要按顺序手工跑四五个脚本，而且**顺序错了会静默出问题**：

- `seed_demo.py` 的虚拟用户要与真实馆藏、真实空间数据关联，所以开放数据必须先导；
- 向量索引不会随导入自动建立，忘了就「语义检索一条都搜不到」；
- `demo_sources.json` 是可再生的，抓取脚本不跑就只能用仓库里那份旧的。

顺序、跳过条件、失败后怎么办，这里都写死了，并且**最后会逐项核对**每个功能
是不是真的有数据 —— 「脚本说成功」和「页面上有东西」是两件事。

## 两档规模

```bash
# 轻量档（默认）：约 1-2 分钟。虚拟用户 + 示例馆藏 + 中文特藏 + 全部扩展功能。
python scripts/init_demo.py

# 完整档：再加约 410 万行真实开放数据（约 3-5 分钟，library.db 到 ~395 MB）
python scripts/init_demo.py --full
```

轻量档不需要 `lib-data/`，任何机器上都能跑出可演示的状态；
完整档需要仓库根目录下有 `lib-data/`（已 gitignore，约 107 MB）。

## 幂等性

重复运行是安全的：所有写入脚本自己就是 upsert + 同步语义。
`--reset` 会先清掉演示数据再重建（真实数据一行不动）。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# `L` 是刻意的短别名：本文件有上百处 `L.ok` / `L.info`，写全名会把正文淹没在
# 模块名前缀里。行尾的 noqa 是给 ruff 看的（N812 要求别名小写）。
from app.cli import support as L  # noqa: E402,N812


# ---------------------------------------------------------------------------
# 每个功能各自「有没有数据可演示」
# ---------------------------------------------------------------------------
#
# 这是脚本的价值所在：前面每一步都可能「成功但什么都没写」。
# 播种脚本是同步语义（产物里没有的 demo 行会被删掉），一次语料调整就可能
# 把某张表清空；而所有脚本都会正常退出。
#
# (功能, 表名, 轻量档最少应有, 完整档最少应有, 说明, 是否只属于完整档)
#
# 「只属于完整档」的不是「不检查」—— 完整档下它们必须达标，
# 只是轻量档本来就没有这些数据，不该判失败。

FEATURES: list[tuple[str, str, int, int, str, bool]] = [
    ("馆藏目录", "books", 10, 100_000, "图书检索 / 架位查询", False),
    ("登录用户", "users", 1, 1, "登录 / 读者画像 / 借阅", False),
    ("知识条目", "knowledge_entries", 1, 1, "RAG 检索与引用", False),
    ("规章", "regulations", 1, 1, "规章检索", False),
    ("借阅记录", "borrowing_records", 1, 1, "借阅分析 / 推荐", False),
    ("偏好标签", "user_preference_tags", 1, 1, "兴趣图谱", False),
    ("特藏条目", "special_collection_items", 10, 10, "特藏数字人文", False),
    ("知识图谱", "knowledge_triples", 10, 1_000, "知识图谱可视化", False),
    ("学习社群", "community_groups", 1, 1, "兴趣社群", False),
    ("社群成员", "community_members", 1, 1, "兴趣社群", False),
    ("虚拟策展", "exhibitions", 1, 1, "AI 主题展线", False),
    ("展线站点", "exhibition_stops", 1, 1, "AI 主题展线", False),
    ("阅读推广", "reading_promotions", 1, 1, "阅读推广智能体", False),
    ("助手记忆", "user_memory_entries", 1, 1, "长期记忆", False),
    ("活动中心", "activities", 1, 1, "活动目录", False),
    ("座位预约", "seat_reservations", 1, 1, "空间分析", True),
    ("研讨室预约", "study_room_reservations", 1, 1, "空间分析", True),
    ("门禁刷卡", "gate_accesses", 1, 1, "空间分析", True),
    ("入馆人次", "gate_visit_counts", 1, 1, "空间分析", True),
    ("备考登记", "exam_prep_registrations", 1, 1, "备考专区依据", True),
    ("空间洞察", "space_insights", 1, 1, "空间分析结论", True),
    ("馆藏洞察", "collection_insights", 1, 1, "馆藏盘点", True),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从 0 到 1 初始化演示数据",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="导入真实开放数据（约 410 万行，需 lib-data/ 目录）",
    )
    parser.add_argument("--reset", action="store_true", help="先清空演示数据再重建")
    parser.add_argument("--offline", action="store_true", help="不联网（跳过 Wikidata 抓取）")
    parser.add_argument("--skip-models", action="store_true", help="不拉取 Ollama 模型")
    parser.add_argument("--skip-vectors", action="store_true", help="不建立向量索引")
    parser.add_argument("--yes", action="store_true", help="不交互，全部按默认继续")
    parser.add_argument("--students", type=int, default=None, help="虚拟学生数量（默认脚本自带规模）")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# 阶段
# ---------------------------------------------------------------------------

#: 记录每个阶段的结果，最后汇总。(名称, 状态, 耗时)
OUTCOMES: list[tuple[str, str, float]] = []


def record(name: str, status: str, seconds: float = 0.0) -> None:
    OUTCOMES.append((name, status, seconds))


def preflight(args: argparse.Namespace) -> bool:
    """环境自检。**只报告，不阻断** —— 缺什么由后面的阶段明确说出来。"""
    L.title("环境自检")

    py = L.python_version()
    if py < (3, 11):
        L.fail(f"Python {py[0]}.{py[1]} 过低，本项目要求 3.11+")
        return False
    L.ok(f"Python {py[0]}.{py[1]}.{py[2]}")

    if L.venv_python().exists():
        L.ok(f"虚拟环境：{L.venv_python()}")
    else:
        L.warn("没有 backend/.venv —— 将用当前解释器；依赖不全时请先跑 start.py")

    node = L.node_version()
    if node:
        L.ok(f"Node {'.'.join(str(p) for p in node)}（前端需要）")
    else:
        L.warn("找不到 node —— 前端跑不起来，数据初始化不受影响")

    if L.ollama_running():
        models = L.ollama_models()
        L.ok(f"Ollama 在跑，已有模型：{', '.join(models) if models else '（无）'}")
    else:
        L.warn(f"Ollama 没在跑（{L.ollama_base()}）—— 语义检索与向量索引会跳过")

    if args.full:
        lib_data = L.ROOT / "lib-data"
        if lib_data.exists():
            entries = [p.name for p in lib_data.iterdir()][:3]
            L.ok(f"lib-data/ 存在（{', '.join(entries)} …）")
        else:
            L.fail("--full 需要 lib-data/ 目录，但根目录下没有它")
            L.info("它是 gitignore 的（约 107 MB），需要单独获取")
            return False

    L.info("")
    # 用 sqlite_path() 而不是 DATA_DIR / "library.db"：DATABASE_URL 可以被覆盖，
    # 拼死路径时这里打印的库和实际写入的库可能不是同一个。
    L.info("数据库：" + str(L.sqlite_path()))
    return True


def stage_base_seed(args: argparse.Namespace) -> bool:
    """基础种子：示例馆藏、管理员、知识条目、规章。幂等。"""
    L.step("基础种子（示例馆藏 / 管理员 / 知识条目 / 规章）")
    result = L.run_python("seed_data.py")
    if not result.ok:
        L.fail(f"seed_data.py 失败（退出码 {result.code}）")
        record("基础种子", "失败", result.seconds)
        return False
    L.ok(f"完成（{L.human_seconds(result.seconds)}）")
    record("基础种子", "完成", result.seconds)
    return True


def stage_wikidata(args: argparse.Namespace) -> bool:
    """抓 Wikidata 语料。已有本地语料且离线时直接复用。"""
    L.step("中文特藏语料（Wikidata，CC0）")
    fixture = L.DATA_DIR / "demo_sources.json"

    if args.offline:
        if fixture.exists():
            size = fixture.stat().st_size
            L.skipped(f"--offline，复用仓库里的语料（{size:,} 字节）")
            record("Wikidata 语料", "复用", 0.0)
            return True
        L.fail("--offline 但本地没有 demo_sources.json，特藏语料无从生成")
        record("Wikidata 语料", "失败", 0.0)
        return False

    result = L.run_python("scripts/fetch_demo_sources.py")
    if not result.ok:
        # 抓取失败不该让整个初始化崩掉：仓库里有语料就能继续
        if fixture.exists():
            L.warn(f"抓取失败，但本地已有语料（{fixture.stat().st_size:,} 字节），继续")
            record("Wikidata 语料", "复用", result.seconds)
            return True
        L.fail("抓取失败且本地没有语料 —— 中文特藏无法生成")
        record("Wikidata 语料", "失败", result.seconds)
        return False

    L.ok(f"抓取完成（{L.human_seconds(result.seconds)}）")
    record("Wikidata 语料", "抓取", result.seconds)
    return True


def stage_open_data(args: argparse.Namespace) -> bool:
    """真实开放数据。只有 --full 才跑。"""
    if not args.full:
        L.step("真实开放数据")
        L.skipped("轻量档跳过（加 --full 导入约 410 万行真实数据）")
        record("开放数据", "跳过", 0.0)
        return True

    L.step("真实开放数据（馆藏 / 学人 / 借阅 / 空间，约 3-5 分钟）")
    L.info("这一步会重建 library.db 里的大表，期间数据库会明显变大")
    if not args.yes and not L.confirm("继续？", default=True):
        L.skipped("用户取消")
        record("开放数据", "取消", 0.0)
        return False

    result = L.run_python("scripts/import_lib_data.py", "--dataset", "all")
    if not result.ok:
        L.fail(f"开放数据导入失败（退出码 {result.code}）")
        record("开放数据", "失败", result.seconds)
        return False
    L.ok(f"完成（{L.human_seconds(result.seconds)}）")
    record("开放数据", "完成", result.seconds)
    return True


def stage_demo_data(args: argparse.Namespace) -> bool:
    """演示数据：虚拟用户、特藏、社群、展线、推广、记忆、活动。"""
    L.step("演示数据（虚拟用户 / 特藏 / 社群 / 展线 / 推广 / 记忆）")
    argv: list[str] = []
    if args.reset:
        argv.append("--reset")
        L.info("--reset：先清空演示数据（真实数据不受影响）")
    if args.students:
        argv += ["--students", str(args.students)]
    if args.skip_vectors:
        argv.append("--skip-vectors")

    result = L.run_python("scripts/seed_demo.py", *argv)
    if not result.ok:
        L.fail(f"seed_demo.py 失败（退出码 {result.code}）")
        record("演示数据", "失败", result.seconds)
        return False
    L.ok(f"完成（{L.human_seconds(result.seconds)}）")
    record("演示数据", "完成", result.seconds)
    return True


def stage_models(args: argparse.Namespace) -> bool:
    """拉取 Ollama 模型。"""
    L.step("Ollama 模型（嵌入 bge-m3 / 重排 bge-reranker-v2-m3）")
    if args.skip_models:
        L.skipped("--skip-models")
        record("Ollama 模型", "跳过", 0.0)
        return True

    if not L.ollama_running():
        L.warn("Ollama 没在跑，跳过模型拉取")
        L.info("装好 Ollama 后重跑本脚本，或手动执行：python pull_models.py")
        record("Ollama 模型", "跳过", 0.0)
        return True

    result = L.run_python("pull_models.py")
    if not result.ok:
        # 模型缺失只影响检索质量，不影响数据完整性 —— 不阻断
        L.warn(f"pull_models.py 退出码 {result.code}，模型可能不完整")
        L.info("缺少嵌入模型时，语义检索与向量索引会不可用")
        record("Ollama 模型", "部分", result.seconds)
        return True
    L.ok(f"完成（{L.human_seconds(result.seconds)}）")
    record("Ollama 模型", "完成", result.seconds)
    return True


def stage_vectors(args: argparse.Namespace) -> bool:
    """建立向量索引。

    **走 API 而不是在进程里调服务函数**：那是用户点按钮时走的同一条路径，
    在进程里复刻一遍等于维护第二份实现。顺带还证明了后端带着新数据能起来。
    """
    L.step("向量索引（知识库 / 规章 / 特藏）")
    if args.skip_vectors:
        L.skipped("--skip-vectors")
        record("向量索引", "跳过", 0.0)
        return True

    if not L.ollama_running():
        L.warn("Ollama 没在跑，无法建立索引")
        L.info("语义检索会搜不到东西。装好 Ollama 后在界面上点「建立向量索引」即可")
        record("向量索引", "跳过", 0.0)
        return True

    service = L.start_backend()
    owns_service = service is not None
    if service is None and not L.http_ok(f"{L.backend_base()}/docs", timeout=2):
        L.fail("后端没起来，无法建立索引")
        record("向量索引", "失败", 0.0)
        return False

    try:
        token = L.admin_token()
        if not token:
            L.fail("拿不到管理员 token，无法建立索引")
            record("向量索引", "失败", 0.0)
            return False

        started = time.time()
        all_ok = True
        for label, path in (
            ("知识库", "/api/v1/knowledge/reindex-all"),
            ("规章", "/api/v1/regulations/reindex-all"),
            ("特藏", "/api/v1/special-collections/reindex"),
        ):
            payload = L.post_api(path, token)
            if payload is None:
                L.warn(f"{label}：索引接口调用失败")
                all_ok = False
                continue
            count = payload.get("indexed", payload.get("total", "?"))
            failed = payload.get("failed") or payload.get("errors") or 0
            L.info(f"{label}：已索引 {count} 条" + (f"，失败 {failed}" if failed else ""))

        # 特藏索引是增量的（只处理 is_vectorized=False 的），再查一次总数确认
        stats = L.get_api("/api/v1/special-collections/graph/stats", token)
        if stats:
            pending = stats.get("items", 0) - stats.get("indexed", 0)
            if pending > 0:
                L.warn(f"仍有 {pending} 条特藏没索引上")
                all_ok = False

        if all_ok:
            L.ok(f"完成（{L.human_seconds(time.time() - started)}）")
            record("向量索引", "完成", time.time() - started)
        else:
            record("向量索引", "部分", time.time() - started)
        return all_ok
    finally:
        if owns_service and service is not None:
            service.stop()
            L.info("已停止临时后端")


def verify(args: argparse.Namespace) -> bool:
    """逐项核对每个功能是否真的有数据。

    **这是整个脚本最该存在的部分。** 前面每一步都能「成功但什么都没写」：
    播种是同步语义，一次语料调整就可能清空某张表，而脚本照常退出 0。
    """
    L.title("完整性自检")

    # 用 sqlite_path() 而不是拼 `data/library.db`：DATABASE_URL 可以被覆盖，
    # 硬编码路径会让我们去核对另一个文件，然后照样报「达标」。
    db_path = L.sqlite_path()
    if not db_path.exists():
        L.fail(f"数据库不存在：{db_path}")
        return False
    L.info(f"核对数据库：{db_path}")

    con = sqlite3.connect(db_path)
    con.execute("PRAGMA temp_store=MEMORY")
    try:
        present = {
            row[0] for row in con.execute("select name from sqlite_master where type='table'").fetchall()
        }
        missing_tables = {t for _, t, _, _, _, _ in FEATURES if t not in present}
        if missing_tables:
            L.fail(f"缺表：{', '.join(sorted(missing_tables))}")
            L.info("数据库结构不完整 —— 先跑一次后端让它执行建表与迁移")
            return False

        shortfalls: list[str] = []
        print()
        print(f"    {'功能':<12}{'实际':>12}{'要求':>12}  说明")
        print("    " + "-" * 62)
        for label, table, light_min, full_min, note, full_only in FEATURES:
            count = con.execute(f'select count(*) from "{table}"').fetchone()[0]

            if full_only and not args.full:
                # 轻量档本来就没有这些数据。显示出来让人知道缺什么、怎么补，
                # 但不算失败 —— 否则 7 项红字会淹没真正的问题。
                print(f"    -- {label:<10}{count:>12,}{'需 --full':>12}  {note}")
                continue

            need = full_min if args.full else light_min
            mark = "OK " if count >= need else "!! "
            print(f"    {mark}{label:<10}{count:>12,}{need:>12,}  {note}")
            if count < need:
                shortfalls.append(f"{label}（{table}）只有 {count:,} 条，需要至少 {need:,}")
    finally:
        con.close()

    print()
    if shortfalls:
        L.fail(f"{len(shortfalls)} 个功能数据不足：")
        for item in shortfalls:
            L.info("- " + item)
        L.info("")
        L.info("常见原因：")
        L.info("  - 只跑了轻量档，但期望的是完整效果 -> 加 --full 重跑")
        L.info("  - 播种脚本报过错但被忽略 -> 往上翻日志找 [XX] 标记")
        L.info("  - 数据库结构陈旧 -> 先启动一次后端执行迁移")
        return False

    skipped = sum(1 for *_, full_only in FEATURES if full_only and not args.full)
    tail = f"（另有 {skipped} 项需 --full）" if skipped else ""
    L.ok(f"检查的 {len(FEATURES) - skipped} 项全部达标{tail}")
    return True


def summary(args: argparse.Namespace, success: bool) -> None:
    L.title("结果")

    print()
    print(f"    {'阶段':<20}{'状态':<10}耗时")
    print("    " + "-" * 44)
    for name, status, seconds in OUTCOMES:
        took = L.human_seconds(seconds) if seconds else "-"
        print(f"    {name:<18}{status:<10}{took}")

    print()
    if success:
        L.ok("初始化完成")
        print()
        L.info("下一步：")
        L.info(f"  启动演示：python {Path(__file__).resolve().parent.parent.parent / 'start.py'}")
        L.info("  或分开起： cd backend && .venv/Scripts/python.exe run.py")
        L.info("             cd frontend && npm run dev")
        print()
        mode = "完整档（含真实开放数据）" if args.full else "轻量档"
        L.info(f"当前模式：{mode}。想要真实馆藏与空间数据请加 --full 重跑。")
    else:
        L.fail("初始化未完成 —— 上面有失败项，修好后重跑本脚本（幂等，可以重复跑）")


def main() -> int:
    L.setup_console()
    args = parse_args()

    L.title("演示数据初始化")
    mode = "完整档" if args.full else "轻量档"
    L.info(f"模式：{mode}" + ("（先重置）" if args.reset else ""))
    L.info(f"仓库：{L.ROOT}")

    if not preflight(args):
        summary(args, success=False)
        return 1

    stages = [
        stage_base_seed,
        stage_wikidata,
        stage_open_data,
        stage_demo_data,
        stage_models,
        stage_vectors,
    ]
    for stage in stages:
        if not stage(args):
            # 演示数据之后的阶段失败不该掩盖前面已经建好的东西；
            # 但没数据就没什么可演示的，停下来让人看清楚。
            summary(args, success=False)
            return 1

    ok = verify(args)
    summary(args, ok)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n中断。已写入的数据不会回滚（脚本是幂等的，可以重跑）。")
        sys.exit(130)

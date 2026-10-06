"""验证 seed_demo 的三件事：填充可用、重复运行幂等、重置干净且不伤真实数据。

## 为什么要有这个脚本

`seed_demo.py` 会写 27 张表里的十几张，而它出错的方式**几乎都是静默的**：

  - 不幂等 → 第二次运行社群成员从 160 涨到 224（踩过）
  - 重置漏表 → `reading_promotions` 残留 3 条（踩过）
  - 外键顺序错 → 删用户时 `FOREIGN KEY constraint failed`（踩过）
  - 字段名错 → 「一个 demo 用户都没有」时才抛 TypeError（踩过）

这四种**没有一种会被单元测试发现**，因为单元测试不碰数据库。
所以需要一个真的跑一遍完整循环、并在每一步断言的脚本。

它会**临时改动数据库**，结束时恢复成「已填充」状态。

用法：
    .venv/Scripts/python.exe scripts/verify_demo_seed.py
"""

from __future__ import annotations

import pathlib
import sqlite3
import subprocess
import sys


sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]

BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.config import sqlite_file_path  # noqa: E402


PY = str(BACKEND / ".venv" / "Scripts" / "python.exe")
# 与写入端同源：见 app.config.sqlite_file_path 的说明
DB = pathlib.Path(sqlite_file_path())
SEEDER = "scripts/seed_demo.py"

# 演示脚本负责填充的表
DEMO_TABLES = [
    "community_groups",
    "community_members",
    "exhibitions",
    "exhibition_stops",
    "reading_promotions",
    "user_memory_entries",
]

# 这些必须在重复运行时**完全不变** —— 它们正是出过幂等 bug 的地方
MUST_BE_STABLE = [
    "demo 特藏",
    "demo 用户",
    "community_groups",
    "community_members",
    "exhibitions",
    "exhibition_stops",
    "reading_promotions",
    "user_memory_entries",
]

problems: list[str] = []


def counts() -> dict[str, int]:
    db = sqlite3.connect(str(DB))
    db.execute("PRAGMA temp_store=MEMORY")
    out: dict[str, int] = {}
    for table in DEMO_TABLES:
        out[table] = db.execute(f"select count(*) from {table}").fetchone()[0]
    out["demo 特藏"] = db.execute(
        "select count(*) from special_collection_items where source_url like 'demo:%'"
    ).fetchone()[0]
    out["demo 用户"] = db.execute("select count(*) from users where username like 'demo_%'").fetchone()[0]
    # 真实数据的锚点
    out["_真实学人档案"] = db.execute(
        "select count(*) from special_collection_items where collection_type='hongshu'"
    ).fetchone()[0]
    out["_真实三元组"] = db.execute(
        "select count(*) from knowledge_triples where source_span not like '%Wikidata %'"
    ).fetchone()[0]
    out["_馆藏"] = db.execute("select count(*) from books").fetchone()[0]
    db.close()
    return out


def run(*args: str) -> None:
    result = subprocess.run(
        [PY, SEEDER, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(BACKEND),
    )
    if result.returncode != 0:
        print((result.stdout or "")[-1500:])
        print((result.stderr or "")[-1500:])
        raise SystemExit(f"seed_demo {' '.join(args)} 退出码 {result.returncode}")


def section(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)


def show(data: dict, keys: list[str]) -> None:
    for key in keys:
        print(f"  {key:<28} {data[key]:>9,}")


REAL_KEYS = ["_真实学人档案", "_真实三元组", "_馆藏"]
DEMO_KEYS = [*DEMO_TABLES, "demo 特藏", "demo 用户"]

# ---- 基线 ----
section("基线（真实数据，脚本不该动它们）")
baseline = counts()
show(baseline, REAL_KEYS)

# ---- 第一轮：填充 ----
section("第一轮：填充")
run()
first = counts()
show(first, DEMO_KEYS)

EXPECTED_MIN = {
    "community_groups": 6,
    "community_members": 20,
    "exhibitions": 2,
    "exhibition_stops": 1,
    "reading_promotions": 3,
    "user_memory_entries": 20,
    "demo 特藏": 60,
}
for table, minimum in EXPECTED_MIN.items():
    if first[table] < minimum:
        problems.append(f"第一轮 {table} 只有 {first[table]}，期望 >= {minimum}")

# 中文特藏必须真的存在 —— 这是整件事的目的
db = sqlite3.connect(str(DB))
db.execute("PRAGMA temp_store=MEMORY")
zh_types = {
    row[0]
    for row in db.execute(
        "select distinct collection_type from special_collection_items where source_url like 'demo:%'"
    )
}
db.close()
for wanted in ("minnan", "language"):
    if wanted not in zh_types:
        problems.append(f"特藏里没有 {wanted} 类别")

# ---- 第二轮：幂等 ----
section("第二轮：再跑一次（下面这些表必须一个数字都不变）")
run()
second = counts()
for key in DEMO_KEYS:
    delta = second[key] - first[key]
    mark = f"  <-- +{delta}" if delta else ""
    print(f"  {key:<28} {second[key]:>9,}{mark}")
for key in MUST_BE_STABLE:
    if second[key] != first[key]:
        problems.append(f"第二轮 {key} 从 {first[key]} 变成 {second[key]}（不幂等）")

# ---- 第三轮：重置 ----
section("第三轮：--reset")
run("--reset")
third = counts()
show(third, DEMO_KEYS)
for table in [*DEMO_TABLES, "demo 特藏", "demo 用户"]:
    if third[table] != 0:
        problems.append(f"reset 后 {table} 还剩 {third[table]} 条")

# ---- 真实数据完整性 ----
section("真实数据完整性")
for key in REAL_KEYS:
    before, after = baseline[key], third[key]
    ok = before == after
    print(f"  {key:<28} {before:>9,} -> {after:>9,}  {'不变' if ok else '** 被改了 **'}")
    if not ok:
        problems.append(f"{key} 被改了：{before} -> {after}")

# ---- 恢复到「已填充」状态，方便直接用 ----
section("恢复：重新填充，留下可直接演示的状态")
run()
final = counts()
show(final, DEMO_KEYS)

section("结论")
if problems:
    print(f"发现问题 {len(problems)} 项：")
    for problem in problems:
        print("  - " + problem)
    raise SystemExit(1)
print("全部通过：填充可用、重复运行幂等、重置干净且不伤真实数据")

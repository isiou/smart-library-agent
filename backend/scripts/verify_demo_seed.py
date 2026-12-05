"""验证 `seed_demo.py` 完整循环：填充可用、重复运行幂等、重置干净且不伤真实数据。"""

from __future__ import annotations

import pathlib
import sys


BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.cli import support as L  # noqa: E402,N812


L.setup_console()

PY = str(L.interpreter())
# 与写入端同源：见 app.config.sqlite_file_path 的说明
DB = L.sqlite_path()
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

# 这些项在重复运行时必须完全不变，幂等出问题最先反映在这里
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
    """统计演示表行数与真实数据锚点。

    Returns:
        处理结果
    """
    db = L.connect_sqlite(DB)
    out: dict[str, int] = {}
    for table in DEMO_TABLES:
        out[table] = db.execute(f"select count(*) from {table}").fetchone()[0]
    out["demo 特藏"] = db.execute(
        "select count(*) from special_collection_items where source_url like 'demo:%'"
    ).fetchone()[0]
    # 转义 LIKE 通配符
    out["demo 用户"] = db.execute(
        "select count(*) from users where username like 'demo\\_%' escape '\\'"
    ).fetchone()[0]
    # 真实数据归属锚点
    out["_真实学人档案"] = db.execute(
        "select count(*) from special_collection_items where source_url like 'libdata:scholar:%'"
    ).fetchone()[0]
    out["_真实三元组"] = db.execute(
        "select count(*) from knowledge_triples t "
        "join special_collection_items i on i.id = t.item_id "
        "where i.source_url not like 'demo:%'"
    ).fetchone()[0]
    out["_馆藏"] = db.execute("select count(*) from books").fetchone()[0]
    db.close()
    return out


def run(*args: str) -> None:
    """跑一遍播种脚本，实时转发输出。

    Args:
        args: 文本结果

    Raises:
        SystemExit: 异常情形
    """
    result = L.run_script([PY, SEEDER, *args])
    if not result.ok:
        raise SystemExit(f"seed_demo {' '.join(args)} 退出码 {result.code}")


def residue() -> dict[str, int]:
    """统计重置后残留的带播种标记的行，不计其它生产者的合法行。

    Returns:
        处理结果
    """
    from scripts.seed_demo import (
        COMMUNITY_THEMES,
        DEMO_PROVIDER,
        DEMO_URL_PREFIX,
        DEMO_USERNAME_PATTERN,
    )

    theme_names = [name for name, _, _ in COMMUNITY_THEMES]
    db = L.connect_sqlite(DB)
    out: dict[str, int] = {}
    out["community_groups"] = db.execute(
        f"select count(*) from community_groups where name in ({','.join('?' * len(theme_names))})",
        theme_names,
    ).fetchone()[0]
    out["community_members"] = db.execute(
        "select count(*) from community_members where group_id in "
        f"(select id from community_groups where name in ({','.join('?' * len(theme_names))}))",
        theme_names,
    ).fetchone()[0]
    out["exhibitions"] = db.execute(
        "select count(*) from exhibitions where provider = ?", (DEMO_PROVIDER,)
    ).fetchone()[0]
    out["exhibition_stops"] = db.execute(
        "select count(*) from exhibition_stops where exhibition_id in "
        "(select id from exhibitions where provider = ?)",
        (DEMO_PROVIDER,),
    ).fetchone()[0]
    out["reading_promotions"] = db.execute(
        "select count(*) from reading_promotions where provider = ?", (DEMO_PROVIDER,)
    ).fetchone()[0]
    # 按 demo 用户统计记忆
    out["user_memory_entries"] = db.execute(
        "select count(*) from user_memory_entries where user_id in "
        "(select id from users where username like ? escape '\\')",
        (DEMO_USERNAME_PATTERN,),
    ).fetchone()[0]
    out["demo 特藏"] = db.execute(
        "select count(*) from special_collection_items where source_url like ?",
        (f"{DEMO_URL_PREFIX}%",),
    ).fetchone()[0]
    out["demo 用户"] = db.execute(
        "select count(*) from users where username like ? escape '\\'",
        (DEMO_USERNAME_PATTERN,),
    ).fetchone()[0]
    db.close()
    return out


def section(title: str) -> None:
    """打印阶段标题。

    Args:
        title: 文本结果
    """
    L.title(title)


def show(data: dict, keys: list[str]) -> None:
    """按表格打印指定项目的数量。

    Args:
        data: 字典结果
        keys: 参数值
    """
    L.table(["项目", "数量"], [[key, f"{data[key]:,}"] for key in keys])


REAL_KEYS = ["_真实学人档案", "_真实三元组", "_馆藏"]
DEMO_KEYS = [*DEMO_TABLES, "demo 特藏", "demo 用户"]

# 基线

section("基线（真实数据，脚本不该动它们）")
baseline = counts()
show(baseline, REAL_KEYS)

# 第一轮：填充

section("第一轮：填充")
run()
first = counts()
show(first, DEMO_KEYS)

EXPECTED_MIN = {
    "community_groups": 6,
    "community_members": 20,
    "exhibitions": 5,
    "exhibition_stops": 40,
    "reading_promotions": 3,
    "user_memory_entries": 20,
    "demo 特藏": 60,
}
for table, minimum in EXPECTED_MIN.items():
    if first[table] < minimum:
        problems.append(f"第一轮 {table} 只有 {first[table]}，期望 >= {minimum}")

# 中文特藏必须真的存在 —— 这是整件事的目的
db = L.connect_sqlite(DB)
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

# 第二轮：幂等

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

# 第三轮：重置

section("第三轮：--reset")
run("--reset")
third = counts()
show(third, DEMO_KEYS)
left = residue()
print("\n  仍残留的「本脚本造的行」（必须全为 0）：")
show(left, list(left))
for key, count in left.items():
    if count:
        problems.append(f"reset 后 {key} 还剩 {count} 条属于本脚本的行")
# 报告其它生产者的数据差额
for table in [*DEMO_TABLES, "demo 特藏", "demo 用户"]:
    other = third[table] - left.get(table, 0)
    if other:
        print(f"  （{table} 另有 {other} 条由其它功能产生，不归本脚本）")

# 真实数据完整性

section("真实数据完整性")
for key in REAL_KEYS:
    before, after = baseline[key], third[key]
    ok = before == after
    print(f"  {key:<28} {before:>9,} -> {after:>9,}  {'不变' if ok else '** 被改了 **'}")
    if not ok:
        problems.append(f"{key} 被改了：{before} -> {after}")

# 恢复到「已填充」状态，方便直接用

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

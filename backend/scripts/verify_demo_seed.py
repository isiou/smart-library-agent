"""验证 `seed_demo.py` 的三件事：填充可用、重复运行幂等、重置干净且不伤真实数据。

这个脚本要拦住的四类静默错误：

- 不幂等：第二次运行社群成员从 160 涨到 224。
- 重置漏表：`reading_promotions` 残留 3 条。
- 外键顺序错：删用户时 `FOREIGN KEY constraint failed`。
- 字段名错：等到「一个 demo 用户都没有」时才抛 TypeError。

这四种没有一种会被单元测试发现，因为单元测试不碰数据库，
所以要一个真的跑完整循环、并在每一步断言的脚本。

它会临时改动数据库，结束时恢复成「已填充」状态。

用法：
    .venv/Scripts/python.exe scripts/verify_demo_seed.py
"""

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
    db = L.connect_sqlite(DB)
    out: dict[str, int] = {}
    for table in DEMO_TABLES:
        out[table] = db.execute(f"select count(*) from {table}").fetchone()[0]
    out["demo 特藏"] = db.execute(
        "select count(*) from special_collection_items where source_url like 'demo:%'"
    ).fetchone()[0]
    # `demo_` 里的 `_` 在 LIKE 里是单字符通配符，不转义会把 `demox0001` 这类账号
    # 一起数进来（SQLite 的 LIKE 没有默认转义字符，必须显式 ESCAPE）。
    out["demo 用户"] = db.execute(
        "select count(*) from users where username like 'demo\\_%' escape '\\'"
    ).fetchone()[0]
    # 真实数据的锚点。
    # 回归绊线：三元组的「真实」只能按归属（`item_id` 指向的条目）判定。
    # 按文字判定（如 `source_span NOT LIKE '%Wikidata %'`）会把人工语料的三元组
    # 算进真实数据，reset 正常删掉它们时反而报「真实数据被改了」。
    # 真实学人条目用 `libdata:scholar:%`。
    # 人工策展语料也可能是 hongshu（卢昌义档案），不能按 collection_type 数；
    # 真实学人档案只认开放数据导入的稳定外部键。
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
    """跑一遍播种脚本。

    走 `support.run_script` 而不是裸 `subprocess.run`：后者不会给子进程设
    `PYTHONIOENCODING=utf-8`，而播种脚本要打印大量中文 —— 在 GBK 控制台下
    子进程会直接抛编码错，父进程只看到一个非 0 退出码。
    这里默认实时转发输出：播种要跑几分钟，全部缓冲到最后会像是卡死了。
    """
    result = L.run_script([PY, SEEDER, *args])
    if not result.ok:
        raise SystemExit(f"seed_demo {' '.join(args)} 退出码 {result.code}")


def residue() -> dict[str, int]:
    """重置后仍然残留的「本脚本造的行」。

    不能简单地断言「表为空」：这几张表还有别的生产者，它们的行是合法的，
    不该被 reset 删掉，也不该让这个脚本报红字（红字会淹没真正的问题）：

    - `community_groups` —— `POST /community/recompute` 会按标签统计新建社群，
      名字形如「科幻研读社」（`f"{theme}研读社"`），与播种脚本的六个主题名不同；
    - `exhibitions` —— 管理员用 AI 策展端点生成的展线，`provider` 为 NULL。

    所以这里只数带播种标记的行：主题名、`provider='demo'`、`demo:` 前缀、
    `demo_` 前缀。标记才是自带的信息，表的总行数不是。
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
    # 记忆按归属（demo 用户）计数，而不是匹配 value 里的文字：与 seed 侧
    # 「助手记忆(按用户)」的删除口径一致，也不会偶然命中真实用户记忆里的字样。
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
        "select count(*) from users where username like ? escape '\\'", (DEMO_USERNAME_PATTERN,)
    ).fetchone()[0]
    db.close()
    return out


def section(title: str) -> None:
    L.title(title)


def show(data: dict, keys: list[str]) -> None:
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
# 表里还有其它生产者写的行是正常的（兴趣图谱重算、AI 策展），
# 但把差额说出来，免得「不等于 0」被误读成没清干净。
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

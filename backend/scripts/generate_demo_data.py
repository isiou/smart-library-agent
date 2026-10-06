"""生成演示用虚拟读者与其行为数据。

用途：在**真实馆藏（453K 册）与真实空间数据（272K 行）之上**，补足"读者侧"的
数据量，以便演示个人阅读画像与空间解读在大数据量下的效果。

## 数据真实性边界（重要）

开放数据里的读者标识是匿名占位值，无法与登录用户关联（实测 JOIN 命中 0 条）。
所以读者侧的数据**无法从开放数据派生**，只能生成。本脚本生成的是**演示数据**，
不是真实读者行为，页面上必须如实标注。

## 可移除性

所有虚拟用户的用户名以 ``demo_`` 开头。``--reset`` 会删除全部 ``demo_`` 用户，
其借阅/偏好/推荐/记忆记录通过外键级联一并清除，**不触碰**真实的 453K 馆藏、
10,417 条学者档案与空间数据。

## 为什么要造"模式"而不是纯随机

纯随机的借阅记录里没有任何可分析的东西，画像功能会显得毫无价值。因此每个虚拟
读者被赋予：

* **主修方向**（60–75% 的借阅集中在 2–3 个中图法大类，其余分散）
* **时段偏好**（早/午/晚三种作息，影响借阅时间戳）
* **兴趣漂移**（后 1/3 的记录里会向另一个方向偏移）

这样"AI 阅读画像"才有真实的模式可发现 —— 也才能诚实地演示它到底能做
什么、不能做什么。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import pathlib
import random
import sys
import time
from datetime import date, datetime, timedelta


BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.config import sqlite_file_path  # noqa: E402


logger = logging.getLogger(__name__)

DEMO_PREFIX = "demo_"
DEMO_PASSWORD = "123456"

# 中文姓氏与常用名，用于拼出可信的姓名（不指向任何真实个人）。
SURNAMES = list("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾")
GIVEN_1 = list("伟芳娜敏静丽强磊洋艳勇军杰娟涛明超秀霞平刚桂英华玉兰春小志建国文海")
GIVEN_2 = list("华明静怡轩宇婷雨泽晨曦子豪梓涵浩然欣怡嘉懿思远若彤")

# 作息类型 → 借阅时刻的分布权重（0–23 时）。
TIME_PATTERNS = {
    "morning": [0, 0, 0, 0, 0, 0, 2, 5, 9, 8, 6, 4, 5, 6, 5, 4, 3, 2, 1, 1, 0, 0, 0, 0],
    "noon": [0, 0, 0, 0, 0, 0, 1, 2, 3, 5, 8, 9, 9, 8, 6, 5, 4, 3, 2, 1, 1, 0, 0, 0],
    "evening": [0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 6, 7, 8, 9, 9, 8, 6, 4, 2, 1, 0],
}

GRADES = ["大一", "大二", "大三", "大四", "研一", "研二", "研三"]

STATUS_WEIGHTS = [("returned", 82), ("borrowed", 10), ("returned_late", 6), ("overdue", 2)]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate demo readers and their activity.")
    parser.add_argument("--students", type=int, default=300, help="how many demo users (default 300)")
    parser.add_argument("--borrowings", type=int, default=120, help="borrowings per user (default 120)")
    parser.add_argument("--seed", type=int, default=20300101, help="RNG seed for reproducibility")
    parser.add_argument("--batch-size", type=int, default=2000, help="rows per commit")
    parser.add_argument("--reset", action="store_true", help="delete existing demo_ users first")
    parser.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    parser.add_argument("--verbose", action="store_true")
    return parser


# ============================================================
# 参考数据：全部读自真实库，不硬编码
# ============================================================


def load_reference(db) -> tuple[list[str], dict[str, list[dict]]]:
    """Real departments + a pool of real books per 中图法 class."""
    departments = [
        row[0]
        for row in db.execute(
            "select department, count(*) c from gate_accesses "
            "where department is not null and department != '' "
            "group by department order by c desc limit 20"
        )
    ]
    if not departments:
        departments = ["信息科学与技术学院", "人文与传播学院", "法学院", "管理学院"]

    pools: dict[str, list[dict]] = {}
    for (category,) in db.execute(
        "select category from books where category is not null and category != '' "
        "group by category order by count(*) desc limit 25"
    ):
        # A bounded sample per class keeps this fast on a 453k-row table.
        rows = db.execute(
            "select id, title from books where category = ? and title is not null and title != '' limit 400",
            (category,),
        ).fetchall()
        if rows:
            pools[category] = [{"id": r[0], "title": r[1]} for r in rows]
    return departments, pools


def weighted_status(rng: random.Random) -> str:
    total = sum(w for _, w in STATUS_WEIGHTS)
    pick = rng.uniform(0, total)
    acc = 0.0
    for name, weight in STATUS_WEIGHTS:
        acc += weight
        if pick <= acc:
            return name
    return "returned"


def pick_time(rng: random.Random, pattern: str, day: date) -> datetime:
    weights = TIME_PATTERNS[pattern]
    hour = rng.choices(range(24), weights=weights, k=1)[0]
    return datetime(day.year, day.month, day.day, hour, rng.randint(0, 59))


# ============================================================
# 生成
# ============================================================


def make_users(rng: random.Random, count: int, departments: list[str]) -> list[dict]:
    users: list[dict] = []
    seen: set[str] = set()
    for i in range(count):
        while True:
            name = rng.choice(SURNAMES) + rng.choice(GIVEN_1) + rng.choice(GIVEN_2)
            if name not in seen:
                seen.add(name)
                break
        dept = rng.choice(departments)
        users.append(
            {
                "username": f"{DEMO_PREFIX}{i + 1:04d}",
                "full_name": name,
                "role": "student",
                "department": dept,
                "major": dept.replace("学院", "") + rng.choice(["", "（实验班）"]),
                "grade": rng.choice(GRADES),
                "index": i,
            }
        )
    return users


def make_profile(rng: random.Random, users: list[dict], pools: dict[str, list[dict]]) -> list[dict]:
    """Attach a persona to each user: primary classes, time pattern, drift target."""
    classes = list(pools)
    for user in users:
        primary = rng.sample(classes, k=rng.choice([1, 2, 2, 3]))
        secondary = rng.sample(
            [c for c in classes if c not in primary], k=min(3, len(classes) - len(primary))
        )
        drift = rng.choice([c for c in classes if c not in primary] or classes)
        user["persona"] = {
            "primary": primary,
            "secondary": secondary,
            "drift": drift,
            "time_pattern": rng.choice(list(TIME_PATTERNS)),
        }
    return users


def make_borrowings(
    rng: random.Random, user: dict, count: int, today: date, pools: dict[str, list[dict]]
) -> list[dict]:
    """Borrowings with a discoverable structure: subject focus, time habit, drift."""
    persona = user["persona"]
    rows: list[dict] = []
    # Spread over ~30 months so a trend is visible.
    span_days = 900
    for n in range(count):
        ratio = n / max(count - 1, 1)
        if ratio < 0.35:
            pool_key = rng.choice(persona["primary"])
        elif ratio < 0.75:
            pool_key = rng.choice(persona["primary"] + persona["secondary"])
        else:
            # Later records drift toward another area — something a profile can notice.
            pool_key = persona["drift"] if rng.random() < 0.55 else rng.choice(persona["primary"])

        pool = pools.get(pool_key) or []
        if not pool:
            continue
        book = rng.choice(pool)
        day_offset = int(span_days * (1 - ratio)) + rng.randint(-25, 25)
        day = max(today - timedelta(days=span_days), today - timedelta(days=max(day_offset, 0)))
        # Skip the winter/summer breaks so the pattern looks like a real term calendar.
        if day.month in (2, 8) and rng.random() < 0.75:
            day = day.replace(month=3 if day.month == 2 else 9, day=min(day.day, 28))

        borrowed_at = pick_time(rng, persona["time_pattern"], day)
        status = weighted_status(rng)
        loan_days = rng.choice([30, 30, 30, 60, 14])
        due = (borrowed_at + timedelta(days=loan_days)).date()
        returned_at = None
        if status in ("returned", "returned_late"):
            keep = loan_days + (rng.randint(0, 12) if status == "returned_late" else rng.randint(-6, 3))
            returned_at = borrowed_at + timedelta(days=max(keep, 1))
            if returned_at.date() > today:
                returned_at = None
                status = "borrowed"
        elif status == "overdue":
            if due > today:
                status = "borrowed"

        rows.append(
            {
                "user_id": user["id"],
                "book_id": book["id"],
                "book_title": book["title"],
                "category": pool_key,
                "borrowed_at": borrowed_at,
                "returned_at": returned_at,
                "due_date": due,
                "status": status,
            }
        )
    return rows


def derive_tags(borrowings: list[dict], rng: random.Random) -> list[dict]:
    """Preference tags derived from the borrowings themselves — same as the real system."""
    counts: dict[str, int] = {}
    for row in borrowings:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:6]
    tags = []
    for category, n in ranked:
        tags.append({"tag": category, "weight": min(100, 40 + n), "source": "borrowing"})
    for extra in rng.sample(["深度学习", "科幻", "考研", "地方文献", "数据分析", "摄影"], k=2):
        tags.append({"tag": extra, "weight": rng.randint(20, 60), "source": "chat"})
    return tags


async def run(args: argparse.Namespace) -> int:
    import sqlite3

    from app.database.session import async_session, init_database
    from app.utils.auth import get_password_hash

    rng = random.Random(args.seed)
    # 与写入端同源：见 app.config.sqlite_file_path 的说明
    db_path = pathlib.Path(sqlite_file_path())
    db = sqlite3.connect(str(db_path))
    db.execute("PRAGMA temp_store=MEMORY")

    departments, pools = load_reference(db)
    db.close()
    print(f"  reference: {len(departments)} departments, {len(pools)} book classes")

    if not pools:
        print("ERROR: books table is empty -- run the catalog import first")
        return 2

    await init_database()

    from sqlalchemy import delete, select

    from app.database.models import (
        BorrowingRecord,
        ChatMessage,
        ChatSession,
        RecommendationRecord,
        User,
        UserMemoryEntry,
        UserPreferenceTag,
    )

    t0 = time.time()
    async with async_session() as session:
        if args.reset:
            existing = (
                (await session.execute(select(User.id).where(User.username.like(f"{DEMO_PREFIX}%"))))
                .scalars()
                .all()
            )
            if existing:
                ids = list(existing)
                for model in (
                    RecommendationRecord,
                    UserPreferenceTag,
                    UserMemoryEntry,
                    BorrowingRecord,
                ):
                    await session.execute(delete(model).where(model.user_id.in_(ids)))
                # chat_messages -> chat_sessions via FK; delete messages first.
                sids = (
                    (await session.execute(select(ChatSession.id).where(ChatSession.user_id.in_(ids))))
                    .scalars()
                    .all()
                )
                if sids:
                    await session.execute(delete(ChatMessage).where(ChatMessage.session_id.in_(sids)))
                    await session.execute(delete(ChatSession).where(ChatSession.id.in_(sids)))
                await session.execute(delete(User).where(User.id.in_(ids)))
                await session.commit()
                print(f"  reset: removed {len(ids)} demo users and their records")
            else:
                print("  reset: no demo users found")

        if args.dry_run:
            users = make_profile(rng, make_users(rng, min(args.students, 3), departments), pools)
            sample = make_borrowings(rng, {**users[0], "id": 1}, 5, date.today(), pools)
            print("  dry-run: nothing written")
            print(f"    sample user  : {users[0]['full_name']} / {users[0]['department']}")
            print(f"    persona      : primary={users[0]['persona']['primary']}")
            print(f"    sample loan  : {sample[0] if sample else '(none)'}")
            return 0

        # All demo users share one bcrypt hash -- hashing 300 times would dominate runtime.
        pwd_hash = await asyncio.to_thread(get_password_hash, DEMO_PASSWORD)

        users = make_profile(rng, make_users(rng, args.students, departments), pools)
        print(f"  creating {len(users)} demo users (password: {DEMO_PASSWORD}) ...")
        for user in users:
            session.add(
                User(
                    username=user["username"],
                    password_hash=pwd_hash,
                    full_name=user["full_name"],
                    role=user["role"],
                    department=user["department"],
                    major=user["major"],
                    grade=user["grade"],
                    preferences=json.dumps(
                        {"demo": True, "persona": user["persona"]["primary"]}, ensure_ascii=False
                    ),
                )
            )
        await session.commit()
        id_rows = (
            await session.execute(select(User.id, User.username).where(User.username.like(f"{DEMO_PREFIX}%")))
        ).all()
        id_by_name = {name: uid for uid, name in id_rows}
        for user in users:
            user["id"] = id_by_name[user["username"]]
        print(f"    done in {time.time() - t0:.1f}s")

    today = date.today()
    total_loans = 0
    t1 = time.time()
    async with async_session() as session:
        for idx, user in enumerate(users, 1):
            rows = make_borrowings(rng, user, args.borrowings, today, pools)
            if rows:
                await session.execute(
                    BorrowingRecord.__table__.insert(),
                    [{k: v for k, v in r.items() if k not in ("book_title", "category")} for r in rows],
                )
                total_loans += len(rows)
            tags = derive_tags(rows, rng)
            if tags:
                await session.execute(
                    UserPreferenceTag.__table__.insert(),
                    [
                        {
                            "user_id": user["id"],
                            "tag": t["tag"],
                            "weight": t["weight"],
                            "source": t["source"],
                        }
                        for t in tags
                    ],
                )
            # A couple of recommendation records so the profile has signal.
            await session.execute(
                RecommendationRecord.__table__.insert(),
                [
                    {
                        "user_id": user["id"],
                        "query_context": rng.choice(
                            ["找几本专业相关的书", "想看点轻松的", "准备考研", "毕业论文选题"]
                        ),
                        "keywords_used": json.dumps(user["persona"]["primary"][:2], ensure_ascii=False),
                        "recommended_books": json.dumps(
                            [
                                b["title"]
                                for c in user["persona"]["primary"][:2]
                                for b in rng.sample(pools[c], k=min(3, len(pools[c])))
                            ],
                            ensure_ascii=False,
                        ),
                        "accepted": rng.random() < 0.55,
                    }
                    for _ in range(rng.randint(2, 5))
                ],
            )
            if idx % 50 == 0 or idx == len(users):
                await session.commit()
                rate = total_loans / max(time.time() - t1, 1e-9)
                print(f"    {idx:>4}/{len(users)} users   {total_loans:>8,} loans   {rate:,.0f}/s")
        await session.commit()

    print()
    print("result:")
    print(f"  demo users    {len(users):,}")
    print(f"  borrowings    {total_loans:,}")
    print(f"  elapsed       {time.time() - t0:.1f}s")
    print(f"  login sample  {users[0]['username']} / {DEMO_PASSWORD}")
    print()
    print("  Remove later with:  --reset")
    return 0


async def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    return await run(args)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

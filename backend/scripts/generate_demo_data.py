"""生成演示用虚拟读者及其行为数据的纯函数，播种入口是 `seed_demo.py`"""

from __future__ import annotations

import logging
import random
from datetime import date, datetime, timedelta

from app.services.reader_profile_service import tags_from_category_counts


logger = logging.getLogger(__name__)

DEMO_PREFIX = "demo_"
DEMO_PASSWORD = "123456"

# 中文姓氏与常用名样本
SURNAMES = list("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾")
GIVEN_1 = list("伟芳娜敏静丽强磊洋艳勇军杰娟涛明超秀霞平刚桂英华玉兰春小志建国文海")
GIVEN_2 = list("华明静怡轩宇婷雨泽晨曦子豪梓涵浩然欣怡嘉懿思远若彤")

# 作息类型到借阅时刻的权重
TIME_PATTERNS = {
    "morning": [0, 0, 0, 0, 0, 0, 2, 5, 9, 8, 6, 4, 5, 6, 5, 4, 3, 2, 1, 1, 0, 0, 0, 0],
    "noon": [0, 0, 0, 0, 0, 0, 1, 2, 3, 5, 8, 9, 9, 8, 6, 5, 4, 3, 2, 1, 1, 0, 0, 0],
    "evening": [0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 6, 7, 8, 9, 9, 8, 6, 4, 2, 1, 0],
}

GRADES = ["大一", "大二", "大三", "大四", "研一", "研二", "研三"]

STATUS_WEIGHTS = [
    ("returned", 82),
    ("borrowed", 10),
    ("returned_late", 6),
    ("overdue", 2),
]

# 从真实库读取的参考数据


def load_reference(db) -> tuple[list[str], dict[str, list[dict]]]:
    """真实的院系列表 + 每个中图法类目下的真实图书池

    Args:
        db: 参数值

    Returns:
        处理结果
    """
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
        # 按类目取有界样本
        rows = db.execute(
            "select id, title from books where category = ? and title is not null and title != '' limit 400",
            (category,),
        ).fetchall()
        if rows:
            pools[category] = [{"id": r[0], "title": r[1]} for r in rows]
    return departments, pools


def weighted_status(rng: random.Random) -> str:
    """按权重抽取借阅状态

    Args:
        rng: 参数值

    Returns:
        文本结果
    """
    total = sum(w for _, w in STATUS_WEIGHTS)
    pick = rng.uniform(0, total)
    acc = 0.0
    for name, weight in STATUS_WEIGHTS:
        acc += weight
        if pick <= acc:
            return name
    return "returned"


def pick_time(rng: random.Random, pattern: str, day: date) -> datetime:
    """按作息类型在给定日期里抽取借阅时刻

    Args:
        rng: 随机数生成器
        pattern: 匹配模式
        day: 日期

    Returns:
        处理结果
    """
    weights = TIME_PATTERNS[pattern]
    hour = rng.choices(range(24), weights=weights, k=1)[0]
    return datetime(day.year, day.month, day.day, hour, rng.randint(0, 59))


# 数据生成


def make_users(rng: random.Random, count: int, departments: list[str]) -> list[dict]:
    """生成 `demo_` 前缀的虚拟用户

    Args:
        rng: 随机数生成器
        count: 生成条数
        departments: 院系列表

    Returns:
        处理结果
    """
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
    """给每位用户挂一个人设：主攻类目、时间习惯、漂移目标

    Args:
        rng: 随机数生成器
        users: 用户列表
        pools: 线程池集合

    Returns:
        处理结果
    """
    classes = list(pools)
    for user in users:
        primary = rng.sample(classes, k=rng.choice([1, 2, 2, 3]))
        secondary = rng.sample(
            [c for c in classes if c not in primary],
            k=min(3, len(classes) - len(primary)),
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
    rng: random.Random,
    user: dict,
    count: int,
    today: date,
    pools: dict[str, list[dict]],
) -> list[dict]:
    """构造有规律可循的借阅记录：学科侧重、时间习惯、兴趣漂移

    Args:
        rng: 随机数生成器
        count: 生成条数
        today: 当天日期
        pools: 线程池集合
        user: 字典结果

    Returns:
        处理结果
    """
    persona = user["persona"]
    rows: list[dict] = []
    # 按约 30 个月铺开趋势数据
    span_days = 900
    for n in range(count):
        ratio = n / max(count - 1, 1)
        if ratio < 0.35:
            pool_key = rng.choice(persona["primary"])
        elif ratio < 0.75:
            pool_key = rng.choice(persona["primary"] + persona["secondary"])
        else:
            # 后期记录向另一领域偏移
            pool_key = persona["drift"] if rng.random() < 0.55 else rng.choice(persona["primary"])

        pool = pools.get(pool_key) or []
        if not pool:
            continue
        book = rng.choice(pool)
        day_offset = int(span_days * (1 - ratio)) + rng.randint(-25, 25)
        day = max(
            today - timedelta(days=span_days),
            today - timedelta(days=max(day_offset, 0)),
        )
        # 跳过寒暑假的分布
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
        elif status == "overdue" and due > today:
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
    """由借阅记录推导偏好标签，与运行时重建走同一条推导

    Args:
        borrowings: 参数值
        rng: 参数值

    Returns:
        处理结果
    """
    counts: dict[str, int] = {}
    for row in borrowings:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
    tags = [dict(item) for item in tags_from_category_counts(counts)]
    for extra in rng.sample(["深度学习", "科幻", "考研", "地方文献", "数据分析", "摄影"], k=2):
        tags.append({"tag": extra, "weight": rng.randint(20, 60), "source": "chat"})
    return tags

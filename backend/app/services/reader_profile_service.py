"""学生个人阅读画像，事实只来自该用户本人的借阅、偏好与推荐反馈。"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    RecommendationRecord,
    User,
    UserPreferenceTag,
)


# 后段相对前段某类目占比变化超过此值，视为兴趣漂移。
DRIFT_DELTA = 0.12
# 覆盖率低于此值时画像不足以支撑结论，要如实说明。
MIN_BORROWINGS_FOR_PROFILE = 5

# 「由借阅派生」标签的来源标记，重新生成只替换这一来源。
BORROWING_TAG_SOURCE = "borrowing"
# 借阅派生标签最多保留几个类目。超过这个数量的类目都是长尾，放上去只是噪音。
BORROWING_TAG_LIMIT = 6
# 标签权重 = 类目借阅次数 + 基数，与演示数据生成器共用同一约定。
BORROWING_TAG_BASE = 40


def tags_from_category_counts(counts: dict[str, int]) -> list[dict]:
    """按「类目 → 借阅次数」推导偏好标签，同次数按类目名排序保证结果确定。"""
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:BORROWING_TAG_LIMIT]
    return [
        {
            "tag": category,
            "weight": min(100, BORROWING_TAG_BASE + n),
            "source": BORROWING_TAG_SOURCE,
        }
        for category, n in ranked
        if category
    ]


async def rebuild_borrowing_tags(session: AsyncSession, user_id: int) -> dict:
    """按借阅记录重建该用户「由借阅派生」的偏好标签，只替换 `borrowing` 来源。"""
    mix = await _category_mix(session, user_id)
    derived = tags_from_category_counts({row["category"]: row["count"] for row in mix})

    await session.execute(
        delete(UserPreferenceTag).where(
            UserPreferenceTag.user_id == user_id,
            UserPreferenceTag.source == BORROWING_TAG_SOURCE,
        )
    )

    # 删掉旧的 borrowing 标签之后再取一次现有标签：剩下的是 chat / feedback 等来源。
    existing = set(
        (await session.execute(select(UserPreferenceTag.tag).where(UserPreferenceTag.user_id == user_id)))
        .scalars()
        .all()
    )

    written, skipped = [], []
    for item in derived:
        if item["tag"] in existing:
            skipped.append(item["tag"])
            continue
        session.add(UserPreferenceTag(user_id=user_id, **item))
        written.append(item["tag"])

    await session.commit()
    return {
        "status": "rebuilt",
        "source": BORROWING_TAG_SOURCE,
        "borrowings": sum(row["count"] for row in mix),
        "categories": len(mix),
        "tags": [item for item in derived if item["tag"] in written],
        "skipped": skipped,
    }


async def _category_mix(session: AsyncSession, user_id: int) -> list[dict]:
    """按类目聚合该用户的借阅次数与占比。"""
    rows = (
        await session.execute(
            select(Book.category, func.count(BorrowingRecord.id))
            .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
            .where(BorrowingRecord.user_id == user_id, Book.category.is_not(None))
            .group_by(Book.category)
            .order_by(func.count(BorrowingRecord.id).desc())
        )
    ).all()
    total = sum(n for _, n in rows) or 1
    return [{"category": c, "count": n, "share": round(n / total, 4)} for c, n in rows if c]


async def _by_hour(session: AsyncSession, user_id: int) -> list[dict]:
    """按小时聚合该用户的借阅次数。"""
    hour = func.strftime("%H", BorrowingRecord.borrowed_at)
    rows = (
        await session.execute(
            select(hour, func.count(BorrowingRecord.id))
            .where(
                BorrowingRecord.user_id == user_id,
                BorrowingRecord.borrowed_at.is_not(None),
            )
            .group_by(hour)
            .order_by(hour)
        )
    ).all()
    return [{"hour": h, "count": n} for h, n in rows if h]


async def _by_weekday(session: AsyncSession, user_id: int) -> list[dict]:
    """按星期聚合借阅次数，SQLite 的 %w 里 0=周日。"""
    dow = func.strftime("%w", BorrowingRecord.borrowed_at)
    rows = (
        await session.execute(
            select(dow, func.count(BorrowingRecord.id))
            .where(
                BorrowingRecord.user_id == user_id,
                BorrowingRecord.borrowed_at.is_not(None),
            )
            .group_by(dow)
            .order_by(dow)
        )
    ).all()
    names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
    return [
        {
            "weekday": names[int(d)] if d and d.isdigit() and int(d) < 7 else str(d),
            "count": n,
        }
        for d, n in rows
        if d
    ]


async def _drift(session: AsyncSession, user_id: int) -> dict:
    """对比阅读历史前后两半段的类目占比，找出兴趣漂移。"""
    times = (
        (
            await session.execute(
                select(BorrowingRecord.borrowed_at)
                .where(
                    BorrowingRecord.user_id == user_id,
                    BorrowingRecord.borrowed_at.is_not(None),
                )
                .order_by(BorrowingRecord.borrowed_at)
            )
        )
        .scalars()
        .all()
    )
    if len(times) < 6:
        return {"sufficient": False}

    midpoint = times[len(times) // 2]

    async def mix(condition) -> list[dict]:
        rows = (
            await session.execute(
                select(Book.category, func.count(BorrowingRecord.id))
                .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
                .where(
                    BorrowingRecord.user_id == user_id,
                    Book.category.is_not(None),
                    condition,
                )
                .group_by(Book.category)
                .order_by(func.count(BorrowingRecord.id).desc())
                .limit(4)
            )
        ).all()
        total = sum(n for _, n in rows) or 1
        return [{"category": c, "count": n, "share": round(n / total, 4)} for c, n in rows if c]

    early = await mix(BorrowingRecord.borrowed_at <= midpoint)
    late = await mix(BorrowingRecord.borrowed_at > midpoint)

    early_map = {r["category"]: r["share"] for r in early}
    late_map = {r["category"]: r["share"] for r in late}
    moved = []
    for category in set(early_map) | set(late_map):
        delta = late_map.get(category, 0.0) - early_map.get(category, 0.0)
        if abs(delta) >= DRIFT_DELTA:
            moved.append(
                {
                    "category": category,
                    "early_share": round(early_map.get(category, 0.0), 4),
                    "late_share": round(late_map.get(category, 0.0), 4),
                    "delta": round(delta, 4),
                    "direction": "上升" if delta > 0 else "下降",
                }
            )
    moved.sort(key=lambda m: abs(m["delta"]), reverse=True)
    return {
        "sufficient": True,
        "split_at": str(midpoint),
        "early_top": early,
        "late_top": late,
        "moved": moved[:4],
    }


def _derived(borrowing: dict, category_mix: list[dict]) -> dict:
    """预先算好常见百分比与比率，避免引用回填校验把合法推导标成编造。"""
    total = borrowing.get("total") or 0
    status = borrowing.get("status_mix") or {}
    timeout = sum(v for k, v in status.items() if "超时" in k)
    released = sum(v for k, v in status.items() if "释放" in k)
    by_hour = borrowing.get("by_hour") or []
    ordered = sorted(by_hour, key=lambda h: h.get("hour") or "")
    top_share = category_mix[0]["share"] if category_mix else 0.0
    return {
        "top_category_share": round(top_share, 4),
        "top3_share": round(sum(c["share"] for c in category_mix[:3]), 4),
        "categories_with_any_borrowing": len(category_mix),
        "peak_vs_trough_ratio": (
            round(max(h["count"] for h in ordered) / max(min(h["count"] for h in ordered), 1), 2)
            if ordered
            else 0
        ),
        "evening_share": 0.0,  # 小时直方图可用时在下面填真值
        "timeout_rate": round(timeout / total, 4) if total else 0.0,
        "release_rate": round(released / total, 4) if total else 0.0,
    }


async def build_reader_facts(session: AsyncSession, user: User) -> dict:
    """组装画像写作所依据的确定性事实，每个数字都来自 SQL。"""
    user_id = user.id

    total = (
        await session.execute(
            select(func.count(BorrowingRecord.id)).where(BorrowingRecord.user_id == user_id)
        )
    ).scalar() or 0

    status_rows = (
        await session.execute(
            select(BorrowingRecord.status, func.count(BorrowingRecord.id))
            .where(BorrowingRecord.user_id == user_id)
            .group_by(BorrowingRecord.status)
        )
    ).all()
    status_mix = {s or "未知": n for s, n in status_rows}

    span = (
        await session.execute(
            select(
                func.min(BorrowingRecord.borrowed_at),
                func.max(BorrowingRecord.borrowed_at),
            ).where(BorrowingRecord.user_id == user_id)
        )
    ).one()

    tags = (
        await session.execute(
            select(
                UserPreferenceTag.tag,
                UserPreferenceTag.weight,
                UserPreferenceTag.source,
            )
            .where(UserPreferenceTag.user_id == user_id)
            .order_by(UserPreferenceTag.weight.desc())
            .limit(12)
        )
    ).all()

    recs = (
        await session.execute(
            select(
                func.count(RecommendationRecord.id),
                func.sum(func.cast(RecommendationRecord.accepted, func.count().type)),
            ).where(RecommendationRecord.user_id == user_id)
        )
    ).one()
    rec_total = int(recs[0] or 0)
    rec_accepted = int(recs[1] or 0) if recs[1] is not None else 0

    # 放几本真实题名，画像才具体，而不是一堆统计数字。
    recent_titles = (
        await session.execute(
            select(Book.title, Book.category)
            .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
            .where(BorrowingRecord.user_id == user_id)
            .order_by(BorrowingRecord.borrowed_at.desc())
            .limit(8)
        )
    ).all()

    category_mix = await _category_mix(session, user_id)
    hours = await _by_hour(session, user_id)
    weekdays = await _by_weekday(session, user_id)
    drift = await _drift(session, user_id)

    borrowed = status_mix.get("borrowed", 0) + status_mix.get("overdue", 0)
    late = status_mix.get("returned_late", 0)
    returned = status_mix.get("returned", 0)
    on_time_rate = round(returned / max(returned + late, 1), 4)

    peak_hour = max(hours, key=lambda h: h["count"]) if hours else None
    busiest_day = max(weekdays, key=lambda d: d["count"]) if weekdays else None

    borrowing = {
        "total": total,
        "status_mix": status_mix,
        "currently_borrowed": borrowed,
        "returned_late": late,
        "on_time_rate": on_time_rate,
        "span_from": str(span[0]) if span[0] else None,
        "span_to": str(span[1]) if span[1] else None,
        "by_category": category_mix[:8],
        "by_hour": hours,
        "by_weekday": weekdays,
        "peak_hour": peak_hour,
        "busiest_weekday": busiest_day,
        "recent_titles": [{"title": t, "category": c} for t, c in recent_titles if t],
    }

    return {
        "reader": {
            "department": user.department or "",
            "major": user.major or "",
            "grade": user.grade or "",
        },
        "sufficient": total >= MIN_BORROWINGS_FOR_PROFILE,
        "borrowing": borrowing,
        "drift": drift,
        "preferences": [{"tag": t, "weight": w, "source": s} for t, w, s in tags],
        "recommendations": {
            "total": rec_total,
            "accepted": rec_accepted,
            "acceptance_rate": round(rec_accepted / rec_total, 4) if rec_total else 0.0,
        },
        "scope_note": ("画像仅基于本人借阅、偏好与推荐反馈，不包含任何到馆、座位或研讨室数据。"),
        # 不放时间戳等易变字段，否则指纹缓存键每次都变、白付 LLM 往返。
        "derived": {
            **_derived(borrowing, category_mix),
            "evening_share": round(
                sum(h["count"] for h in hours if h["hour"] and int(h["hour"]) >= 18)
                / max(sum(h["count"] for h in hours), 1),
                4,
            ),
        },
    }


__all__ = [
    "DRIFT_DELTA",
    "MIN_BORROWINGS_FOR_PROFILE",
    "build_reader_facts",
]

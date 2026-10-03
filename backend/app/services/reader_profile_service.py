"""学生个人阅读画像。

## 为什么单独一个服务

画像的事实来源**只有该登录用户自己的行为**：借阅记录、偏好标签、推荐反馈。
这不是偷懒，而是数据边界决定的 —— 开放数据里的读者标识是匿名占位值，
与登录用户**无法关联**（实测 `seat_reservations.student_id` 与 `users.username`
JOIN 命中 0 条）。所以「你常去的座位区」这类结论在本项目里做不到，
服务里也绝不引入空间数据。

## 性能

全部用 SQL 聚合，且**每条查询都按 user_id 过滤**（该列有索引）。
单用户 120 条借阅的记录量下，整组查询在毫秒级。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    RecommendationRecord,
    User,
    UserPreferenceTag,
)


# 判断「借阅偏好是否集中」的阈值：单一类目占比超过此值即视为有明显倾向。
FOCUS_SHARE = 0.25
# 后段相对前段某类目占比变化超过此值，视为兴趣漂移。
DRIFT_DELTA = 0.12
# 覆盖率低于此值时画像不足以支撑结论，要如实说明。
MIN_BORROWINGS_FOR_PROFILE = 5


async def _category_mix(session: AsyncSession, user_id: int) -> list[dict]:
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
    hour = func.strftime("%H", BorrowingRecord.borrowed_at)
    rows = (
        await session.execute(
            select(hour, func.count(BorrowingRecord.id))
            .where(BorrowingRecord.user_id == user_id, BorrowingRecord.borrowed_at.is_not(None))
            .group_by(hour)
            .order_by(hour)
        )
    ).all()
    return [{"hour": h, "count": n} for h, n in rows if h]


async def _by_weekday(session: AsyncSession, user_id: int) -> list[dict]:
    """0=Sunday … 6=Saturday in SQLite's %w."""
    dow = func.strftime("%w", BorrowingRecord.borrowed_at)
    rows = (
        await session.execute(
            select(dow, func.count(BorrowingRecord.id))
            .where(BorrowingRecord.user_id == user_id, BorrowingRecord.borrowed_at.is_not(None))
            .group_by(dow)
            .order_by(dow)
        )
    ).all()
    names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
    return [
        {"weekday": names[int(d)] if d and d.isdigit() and int(d) < 7 else str(d), "count": n}
        for d, n in rows
        if d
    ]


async def _drift(session: AsyncSession, user_id: int) -> dict:
    """Compare the first and second half of the reading history.

    Interest drift is one of the few genuinely interesting things a profile can
    surface, and it needs the rows split by time rather than aggregated once.
    """
    times = (
        (
            await session.execute(
                select(BorrowingRecord.borrowed_at)
                .where(BorrowingRecord.user_id == user_id, BorrowingRecord.borrowed_at.is_not(None))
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
    """Percentages and ratios the model would otherwise compute itself.

    Without these the LLM derives them anyway — correctly, but the citation tripwire
    then flags every derived figure as "not present in the facts", which buries the
    real signal (an actually invented number) in noise. Pre-computing the obvious
    aggregates keeps the tripwire meaningful.
    """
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
            round(ordered[-1]["count"] / max(min(h["count"] for h in ordered), 1), 2) if ordered else 0
        ),
        "evening_share": 0.0,  # filled below when the hour histogram is usable
        "timeout_rate": round(timeout / total, 4) if total else 0.0,
        "release_rate": round(released / total, 4) if total else 0.0,
    }


async def build_reader_facts(session: AsyncSession, user: User) -> dict:
    """Assemble the deterministic facts a profile is written from.

    Every number here comes from SQL; the LLM that consumes this never computes.
    """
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
            select(UserPreferenceTag.tag, UserPreferenceTag.weight, UserPreferenceTag.source)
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

    # A few real titles make the profile concrete rather than statistical.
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
        "scope_note": (
            "本画像仅基于该读者本人的借阅、偏好与推荐反馈。"
            "馆藏开放数据中的读者标识是匿名化占位值，无法与账号关联，"
            "因此不包含任何到馆、座位或研讨室数据。"
        ),
        # NOTE: do NOT put a timestamp in here. `analysis_service.fingerprint`
        # hashes this whole payload, so any volatile field makes the cache key change
        # on every call and every request pays for a fresh LLM round-trip. Rendering
        # time is recorded on the AiAnalysis row instead.
        "derived": {
            **_derived(borrowing, category_mix),
            "evening_share": round(
                sum(h["count"] for h in hours if h["hour"] and int(h["hour"]) >= 18)
                / max(sum(h["count"] for h in hours), 1),
                4,
            ),
        },
    }


def summarise_focus(category_mix: list[dict]) -> dict:
    """Which classes dominate, and whether the focus is concentrated at all."""
    if not category_mix:
        return {"concentrated": False}
    top = category_mix[0]
    return {
        "concentrated": top["share"] >= FOCUS_SHARE,
        "top_category": top["category"],
        "top_share": top["share"],
        "distinct_categories": len(category_mix),
    }


__all__ = [
    "DRIFT_DELTA",
    "FOCUS_SHARE",
    "MIN_BORROWINGS_FOR_PROFILE",
    "build_reader_facts",
    "summarise_focus",
]

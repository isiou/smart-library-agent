"""空间维度服务（大赛四大维度之一：空间）。

数据源是图书馆开放数据的 4 份空间类数据集：

| 数据集           | 行数    | 关键字段                                  |
| ---------------- | ------- | ----------------------------------------- |
| 座位预约.csv     | 49,466  | 楼层 / 区域 / 座位号 / 时段 / 状态        |
| 研讨室预约.xlsx  | 17,430  | 研讨室 / 时段 / 组员 / 日期               |
| 门禁刷卡.xlsx    | 168,068 | 时间戳（毫秒）/ 通道 / 院系 / 性别        |
| 门禁入馆人次.xlsx| 56,817  | 读者 / 院系 / 累计到馆次数                |

## 为什么只做分布级结论

开放数据里的读者标识是**匿名化占位值**：56,817 行只有 5,183 个唯一 ID
（复用 11×），其中 78.1% 对应多个院系。所以「某位读者」的任何结论都不可信。

但空间数据天然是**分布级**的 —— 我们真正要回答的是「哪个区域最挤」
「哪个时段是高峰」「哪个院系来得最多」。聚合到楼层/区域/时段/院系之后，
这些结论是可靠的，也正是空间改造决策需要的。

因此本模块 **只产出聚合结论**，不产出任何面向个人的推荐。

## 性能约束

门禁刷卡有 168,068 行、座位预约 49,466 行。所有分析**必须下推到 SQL 聚合**，
结果集恒定小（楼层数 ≤5、时段数 ≤3、院系数 ≤30、小时数 =24）。
绝不要把整表读进 Python —— 本项目已经因此出过一次生产事故
（馆藏分析把 453,233 册读进内存，占 3 GB、十几分钟不结束，并把整个数据库锁死）。
"""

from __future__ import annotations

import asyncio
import csv
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import (
    ExamPrepRegistration,
    GateAccess,
    GateVisitCount,
    SeatReservation,
    SpaceInsight,
    StudyRoomReservation,
)


logger = logging.getLogger(__name__)

# 判定阈值 —— 与馆藏分析一样做成模块常量，便于复核结论。
#
# 高峰的定义是**相对于最忙的那一小时**，不是占全天的固定百分比。
# 曾经的教训：用「单小时占全天 >12%」时，实测最高峰（18:00，19,380 次）只占
# 11.70%，于是没有任何小时达标，整条高峰洞察被**静默丢弃** —— 页面显示正常，
# 只是少了一条最重要的结论。固定百分比在不同客流分布下并不可靠。
PEAK_HOUR_RATIO = 0.7  # 达到最忙小时 70% 的时段算高峰
QUIET_HOUR_RATIO = 0.15  # 低于最忙小时 15% 的时段算低谷（可考虑他用）
AREA_IMBALANCE_RATIO = 2.0  # 最热区域 / 最冷区域 >2× 视为分布失衡
# 冷区占比低于此值时，更可能是「该区域本来就不是自习区」而非「无人使用」，
# 结论要换成后者，不能给出误导性的「413 倍」。
AREA_NEGLIGIBLE_SHARE = 0.01
TIMEOUT_RATE_ALERT = 0.05  # 超时签退率 >5% 需要提示
RELEASE_RATE_ALERT = 0.03  # 预约后释放（未到）率 >3% 需要提示
ROOM_UNDERUSED_SHARE = 0.5  # 房间使用量低于均值 50% 视为低效
MAX_INSIGHTS = 8
SAMPLE_SIZE = 8

BATCH_SIZE = 2000


# ============================================================
# 解析：纯函数，便于单测
# ============================================================


def _clean(value: Any) -> str:
    """Normalise a cell: the seat CSV has trailing tabs on the student id."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value).strip().strip("\t").strip()


def parse_datetime(value: Any) -> datetime | None:
    """Parse the several date formats this dataset mixes.

    Seat CSV uses ``2022/3/16 9:52``; gate access uses ``2024-12-31 22:54:16.710``;
    room reservations use ``2018-01-07``. Returns None instead of raising so one bad
    cell cannot abort a 168k-row import.
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = _clean(value)
    if not text:
        return None
    # Trim sub-second precision that strptime's %f handles inconsistently across versions.
    if "." in text:
        text = text.split(".", 1)[0]
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_date(value: Any) -> date | None:
    parsed = parse_datetime(value)
    return parsed.date() if parsed else None


def parse_member_count(members: Any) -> int:
    """研讨室「组员」是逗号分隔的账号串；人数 = 组员数 + 预约人自己。"""
    text = _clean(members)
    if not text:
        return 1
    parts = [p.strip() for p in text.replace("，", ",").split(",") if p.strip()]
    return len(parts) + 1


# ============================================================
# 迭代器：产出字典行，供导入器消费
# ============================================================


def iter_seat_rows(path: Path) -> Iterator[dict]:
    """座位预约.csv（GBK，学号带尾随制表符）。"""
    with path.open("r", encoding="gbk", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            yield {
                "student_id": _clean(row.get("学号"))[:40],
                "floor": _clean(row.get("楼层"))[:10],
                "area": _clean(row.get("区域"))[:20],
                "seat_no": _clean(row.get("座位号"))[:20],
                "reserve_date": parse_date(row.get("预约日期")),
                "time_slot": _clean(row.get("时间段"))[:20],
                "status": _clean(row.get("状态"))[:20],
                "reserved_at": parse_datetime(row.get("预约时间")),
                "checkin_out_at": parse_datetime(row.get("签到/签退时间")),
            }


def _xlsx_rows(path: Path, sheet: str | None = None, header_row: int = 1) -> Iterator[tuple]:
    """Yield data rows from an xlsx sheet.

    ``header_row`` lets callers skip a merged pseudo-header row: the study-room
    sheet has 「预约记录」 in row 1 and the real header in row 2.
    """
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
        for index, row in enumerate(ws.iter_rows(values_only=True), start=1):
            if index < header_row:
                continue
            yield row
    finally:
        wb.close()


def _cell(row: tuple, index: dict[str, int], name: str) -> Any:
    """Read a named column out of a header-indexed row.

    Deliberately a module-level function taking ``row`` explicitly. An inner
    ``def cell(name)`` closing over the loop variable trips ruff's B023 and is a
    genuine latent bug: the closure would see whatever ``row`` holds when it is
    finally called, not the row it was defined for.
    """
    i = index.get(name)
    return row[i] if i is not None and i < len(row) else None


def iter_room_rows(path: Path) -> Iterator[dict]:
    """研讨室预约.xlsx，工作表「签到记录」，真实表头在第 2 行。"""
    rows = _xlsx_rows(path, sheet="签到记录", header_row=2)
    header = [_clean(v) for v in next(rows, ())]
    index = {name: i for i, name in enumerate(header) if name}
    for row in rows:
        if not any(row):
            continue

        members = _clean(_cell(row, index, "组员"))
        yield {
            "term": _clean(_cell(row, index, "学期代码"))[:20],
            "account": _clean(_cell(row, index, "账号"))[:40],
            "members": members,
            "member_count": parse_member_count(members),
            "room": _clean(_cell(row, index, "研讨室"))[:60],
            "time_slot": _clean(_cell(row, index, "时间段"))[:30],
            "reserve_date": parse_date(_cell(row, index, "日期")),
        }


def iter_gate_rows(path: Path) -> Iterator[dict]:
    """门禁刷卡.xlsx，工作表 Sheet2，表头在第 1 行。"""
    rows = _xlsx_rows(path, sheet="Sheet2", header_row=1)
    header = [_clean(v) for v in next(rows, ())]
    index = {name: i for i, name in enumerate(header) if name}
    for row in rows:
        if not any(row):
            continue

        yield {
            "reader_id": _clean(_cell(row, index, "ReadNum"))[:40],
            "gender": _clean(_cell(row, index, "Gender"))[:4],
            "accessed_at": parse_datetime(_cell(row, index, "Cdate")),
            "gate": _clean(_cell(row, index, "InPort"))[:20],
            "department": _clean(_cell(row, index, "DEPARTMENT"))[:80],
        }


def iter_visit_rows(path: Path) -> Iterator[dict]:
    """门禁入馆人次.xlsx，工作表 Sheet1（累计次数，无时间维度）。"""
    rows = _xlsx_rows(path, sheet="Sheet1", header_row=1)
    header = [_clean(v) for v in next(rows, ())]
    index = {name: i for i, name in enumerate(header) if name}
    for row in rows:
        if not any(row):
            continue

        count_raw = _clean(_cell(row, index, "CNT"))
        try:
            count = int(float(count_raw))
        except (TypeError, ValueError):
            count = 0
        yield {
            "reader_id": _clean(_cell(row, index, "ReadNum"))[:40],
            "department": _clean(_cell(row, index, "DEPARTMENT"))[:80],
            "visit_count": count,
        }


# ============================================================
# 导入
# ============================================================


async def _bulk_insert(
    session_factory: async_sessionmaker[AsyncSession],
    model,
    rows: Iterable[dict],
    *,
    batch_size: int = BATCH_SIZE,
) -> int:
    """Insert rows in batches, one session per batch.

    One session per batch keeps a single transaction from growing large enough to
    need SQLite temp storage (which is denied in this environment — see
    ``AGENTS.md`` and the ``temp_store=MEMORY`` pragma note).
    """
    total = 0
    batch: list[dict] = []
    async with session_factory() as session:
        for row in rows:
            batch.append(row)
            if len(batch) >= batch_size:
                await session.execute(model.__table__.insert(), batch)
                await session.commit()
                total += len(batch)
                batch = []
        if batch:
            await session.execute(model.__table__.insert(), batch)
            await session.commit()
            total += len(batch)
    return total


async def _replace_dataset(
    session_factory: async_sessionmaker[AsyncSession],
    model,
    rows: Iterable[dict],
) -> int:
    """Truncate then load — these datasets are independent snapshots, so a full
    replace is both correct and idempotent (re-running never duplicates)."""
    async with session_factory() as session:
        await session.execute(delete(model))
        await session.commit()
    return await _bulk_insert(session_factory, model, rows)


async def import_seat_reservations(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, SeatReservation, iter_seat_rows(path))


async def import_study_rooms(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, StudyRoomReservation, iter_room_rows(path))


async def import_gate_accesses(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, GateAccess, iter_gate_rows(path))


async def import_gate_visit_counts(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, GateVisitCount, iter_visit_rows(path))


# ============================================================
# 分析：全部 SQL 聚合，结果集恒定小
# ============================================================


@dataclass
class SpaceInsightDraft:
    kind: str
    title: str
    detail: str
    severity: str = "info"
    evidence: dict = field(default_factory=dict)


async def _seat_by_area(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(SeatReservation.area, func.count(SeatReservation.id))
            .where(SeatReservation.area.is_not(None), SeatReservation.area != "")
            .group_by(SeatReservation.area)
            .order_by(func.count(SeatReservation.id).desc())
        )
    ).all()
    return [{"area": a, "count": c} for a, c in rows]


async def _seat_by_floor(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(SeatReservation.floor, func.count(SeatReservation.id))
            .where(SeatReservation.floor.is_not(None), SeatReservation.floor != "")
            .group_by(SeatReservation.floor)
            .order_by(SeatReservation.floor)
        )
    ).all()
    return [{"floor": f, "count": c} for f, c in rows]


async def _seat_by_slot(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(SeatReservation.time_slot, func.count(SeatReservation.id))
            .where(SeatReservation.time_slot.is_not(None), SeatReservation.time_slot != "")
            .group_by(SeatReservation.time_slot)
            .order_by(SeatReservation.time_slot)
        )
    ).all()
    return [{"slot": s, "count": c} for s, c in rows]


async def _seat_status_mix(session: AsyncSession) -> dict[str, int]:
    rows = (
        await session.execute(
            select(SeatReservation.status, func.count(SeatReservation.id)).group_by(SeatReservation.status)
        )
    ).all()
    return {status or "未知": count for status, count in rows}


async def _gate_by_hour(session: AsyncSession) -> list[dict]:
    """Visits per hour of day. SQLite extracts the hour with strftime."""
    hour = func.strftime("%H", GateAccess.accessed_at)
    rows = (
        await session.execute(
            select(hour, func.count(GateAccess.id))
            .where(GateAccess.accessed_at.is_not(None))
            .group_by(hour)
            .order_by(hour)
        )
    ).all()
    return [{"hour": h, "count": c} for h, c in rows if h is not None]


async def _gate_by_gate(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(GateAccess.gate, func.count(GateAccess.id))
            .where(GateAccess.gate.is_not(None), GateAccess.gate != "")
            .group_by(GateAccess.gate)
            .order_by(func.count(GateAccess.id).desc())
        )
    ).all()
    return [{"gate": g, "count": c} for g, c in rows]


async def _gate_by_department(session: AsyncSession, limit: int = 10) -> dict:
    """Top-N departments. **The list is truncated** — the caller must say so.

    It used to return a bare list, and an AI reading the facts correctly noticed that
    the listed departments summed to 142,882 against a 165,656 total, then attributed
    the 13.7% gap to missing data. The data was complete (27 departments, none blank);
    the gap was simply the 17 departments cut off by ``limit``. Exposing a truncated
    list without labelling it invites exactly that misreading, so the coverage now
    travels with the data.
    """
    rows = (
        await session.execute(
            select(GateAccess.department, func.count(GateAccess.id))
            .where(GateAccess.department.is_not(None), GateAccess.department != "")
            .group_by(GateAccess.department)
            .order_by(func.count(GateAccess.id).desc())
        )
    ).all()
    listed = [{"department": d, "count": c} for d, c in rows[:limit]]
    total_records = sum(c for _, c in rows)
    listed_count = sum(item["count"] for item in listed)
    return {
        "listed": listed,
        "distinct_departments": len(rows),
        "listed_departments": len(listed),
        "total_records": total_records,
        "listed_records": listed_count,
        # 明细不闭合时的差额，明确标注为「未列出的院系」而不是「数据缺失」。
        "other_departments_records": total_records - listed_count,
        "truncated": len(rows) > len(listed),
    }


async def _room_usage(session: AsyncSession) -> list[dict]:
    """Per-room booking count + average group size. Bounded by room count."""
    rows = (
        await session.execute(
            select(
                StudyRoomReservation.room,
                func.count(StudyRoomReservation.id),
                func.avg(StudyRoomReservation.member_count),
            )
            .where(StudyRoomReservation.room.is_not(None), StudyRoomReservation.room != "")
            .group_by(StudyRoomReservation.room)
            .order_by(func.count(StudyRoomReservation.id).desc())
        )
    ).all()
    return [{"room": r, "bookings": c, "avg_members": round(float(avg or 0), 1)} for r, c, avg in rows]


async def _visit_stats(session: AsyncSession) -> dict:
    """Heavy users + department distribution, from the cumulative count table."""
    total = (await session.execute(select(func.count(GateVisitCount.id)))).scalar() or 0
    if not total:
        return {"readers": 0}
    total_visits = (await session.execute(select(func.sum(GateVisitCount.visit_count)))).scalar() or 0
    median = (
        await session.execute(
            select(GateVisitCount.visit_count)
            .order_by(GateVisitCount.visit_count)
            .offset(total // 2)
            .limit(1)
        )
    ).scalar() or 0
    heavy = (
        await session.execute(select(func.count(GateVisitCount.id)).where(GateVisitCount.visit_count >= 100))
    ).scalar() or 0
    zero = (
        await session.execute(select(func.count(GateVisitCount.id)).where(GateVisitCount.visit_count == 0))
    ).scalar() or 0
    return {
        "readers": total,
        "total_visits": int(total_visits),
        "median_visits": int(median),
        "heavy_readers": heavy,
        "never_visited": zero,
        "avg_visits": round(total_visits / total, 1) if total else 0,
    }


# ============================================================
# 纯函数：聚合结果 → 洞察
# ============================================================


def build_space_insights(
    *,
    seat_by_area: list[dict],
    seat_by_floor: list[dict],
    seat_by_slot: list[dict],
    seat_status: dict[str, int],
    gate_by_hour: list[dict],
    gate_by_gate: list[dict],
    gate_by_department: dict,
    room_usage: list[dict],
    visit_stats: dict,
    exam_stats: dict | None = None,
) -> list[SpaceInsightDraft]:
    """Turn aggregates into insight drafts. No database access."""
    drafts: list[SpaceInsightDraft] = []

    # ---- 1) 入馆高峰时段 ----
    total_access = sum(h["count"] for h in gate_by_hour)
    if total_access:
        busiest = max(gate_by_hour, key=lambda h: h["count"])
        # Relative to the busiest hour, not a fixed share of the day — see the
        # PEAK_HOUR_RATIO comment for why the fixed share silently produced nothing.
        peaks = [h for h in gate_by_hour if h["count"] >= busiest["count"] * PEAK_HOUR_RATIO]
        peaks.sort(key=lambda h: h["count"], reverse=True)
        quiet = [h for h in gate_by_hour if h["count"] <= busiest["count"] * QUIET_HOUR_RATIO]
        if peaks:
            span = f"{peaks[-1]['hour']}:00–{int(peaks[0]['hour']) + 1}:00"
            drafts.append(
                SpaceInsightDraft(
                    kind="peak_hours",
                    severity="high",
                    title=(
                        f"入馆高峰 {span}（最忙 {busiest['hour']}:00，"
                        f"{busiest['count']:,} 次，占全天 {busiest['count'] / total_access:.1%}）"
                    ),
                    detail=(
                        f"全天共 {total_access:,} 次刷卡。高峰小时："
                        + "、".join(f"{h['hour']}:00（{h['count']:,}）" for h in peaks[:6])
                        + "。建议在这些时段增开通道或加派引导，把需要排队的事务"
                        "（借还、办证、咨询）引导到低谷时段"
                        + ("：" + "、".join(f"{h['hour']}:00" for h in quiet[:4]) + "。" if quiet else "。")
                    ),
                    evidence={
                        "peak_hours": peaks[:8],
                        "quiet_hours": quiet[:8],
                        "busiest": busiest,
                        "total": total_access,
                    },
                )
            )

    # ---- 2) 区域分布失衡 ----
    if len(seat_by_area) >= 2:
        total_seat_area = sum(a["count"] for a in seat_by_area)
        hottest, coldest = seat_by_area[0], seat_by_area[-1]
        coldest_share = coldest["count"] / max(total_seat_area, 1)
        ratio = hottest["count"] / max(coldest["count"], 1)
        if coldest_share < AREA_NEGLIGIBLE_SHARE:
            # 56 条记录 vs 23,156 条 —— 这不是「冷门自习区」，而更可能根本不是自习区。
            # 给出「413 倍」是算术正确但会误导决策的结论。
            drafts.append(
                SpaceInsightDraft(
                    kind="area_imbalance",
                    severity="info",
                    title=f"{coldest['area']}区几乎没有座位预约（{coldest['count']:,} 次，占 {coldest_share:.2%}）",
                    detail=(
                        "各区域预约量："
                        + "、".join(f"{a['area']}区 {a['count']:,}" for a in seat_by_area)
                        + f"。{coldest['area']}区的量级说明它大概率**不是自习座位区**"
                        "（可能是服务台、展区或非预约区域），因此不应按「冷门区域」去改造。"
                        f"真正需要关注的是{hottest['area']}区与其他自习区的落差。"
                    ),
                    evidence={"by_area": seat_by_area, "coldest_share": round(coldest_share, 5)},
                )
            )
        elif ratio >= AREA_IMBALANCE_RATIO:
            drafts.append(
                SpaceInsightDraft(
                    kind="area_imbalance",
                    severity="high" if ratio >= 3 else "medium",
                    title=f"座位使用不均：{hottest['area']}区是{coldest['area']}区的 {ratio:.1f} 倍",
                    detail=(
                        f"{hottest['area']}区 {hottest['count']:,} 次预约，"
                        f"{coldest['area']}区仅 {coldest['count']:,} 次。"
                        "建议：① 在冷区增加电源插座、台灯与静音舱等吸引力设施；"
                        "② 把热门区的部分座位改为短时预约以提高周转；"
                        "③ 用引导屏实时显示各区空位。"
                    ),
                    evidence={"by_area": seat_by_area, "ratio": round(ratio, 2)},
                )
            )

    # ---- 3) 时段需求 ----
    if seat_by_slot:
        busiest = max(seat_by_slot, key=lambda s: s["count"])
        drafts.append(
            SpaceInsightDraft(
                kind="slot_demand",
                severity="info",
                title=f"最紧张的时段是 {busiest['slot']}",
                detail=(
                    "各时段预约量："
                    + "、".join(f"{s['slot']} {s['count']:,} 次" for s in seat_by_slot)
                    + "。可据此动态调整开放区域与工作人员排班。"
                ),
                evidence={"by_slot": seat_by_slot},
            )
        )

    # ---- 4) 超时与爽约 ----
    total_seat = sum(seat_status.values())
    if total_seat:
        timeout = sum(v for k, v in seat_status.items() if "超时" in k)
        released = sum(v for k, v in seat_status.items() if "释放" in k)
        timeout_rate = timeout / total_seat
        release_rate = released / total_seat
        if timeout_rate >= TIMEOUT_RATE_ALERT or release_rate >= RELEASE_RATE_ALERT:
            drafts.append(
                SpaceInsightDraft(
                    kind="timeout_rate",
                    severity="medium" if max(timeout_rate, release_rate) < 0.1 else "high",
                    title=f"座位使用纪律：超时签退 {timeout_rate:.1%}，预约未到 {release_rate:.1%}",
                    detail=(
                        f"共 {total_seat:,} 条预约：超时签退 {timeout:,} 条、释放（未到）{released:,} 条。"
                        "建议引入信用积分与到点提醒；对连续爽约的账号限制预约优先级，"
                        "把释放出的座位实时回池供他人预约。"
                    ),
                    evidence={
                        "status_mix": seat_status,
                        "timeout_rate": round(timeout_rate, 4),
                        "release_rate": round(release_rate, 4),
                    },
                )
            )

    # ---- 5) 研讨室利用 ----
    if room_usage:
        bookings = [r["bookings"] for r in room_usage]
        avg = sum(bookings) / len(bookings)
        underused = [r for r in room_usage if r["bookings"] < avg * ROOM_UNDERUSED_SHARE]
        busiest_room = room_usage[0]
        avg_members = sum(r["avg_members"] for r in room_usage) / len(room_usage)
        drafts.append(
            SpaceInsightDraft(
                kind="room_utilization",
                severity="medium" if underused else "info",
                title=f"研讨室 {len(room_usage)} 间，最热 {busiest_room['room']}（{busiest_room['bookings']:,} 次）",
                detail=(
                    f"平均每间 {avg:,.0f} 次预约，平均到组 {avg_members:.1f} 人。"
                    + (
                        f"其中 {len(underused)} 间低于均值一半，建议改造成小组自习位或静音舱。"
                        if underused
                        else "各房间利用较为均衡。"
                    )
                ),
                evidence={
                    "rooms": room_usage[:10],
                    "underused": underused[:6],
                    "avg_bookings": round(avg, 1),
                    "avg_members": round(avg_members, 1),
                },
            )
        )

    # ---- 6) 到馆频次结构 ----
    if visit_stats.get("readers"):
        drafts.append(
            SpaceInsightDraft(
                kind="gate_flow",
                severity="info",
                title=(
                    f"{visit_stats['readers']:,} 名读者累计到馆 {visit_stats['total_visits']:,} 次"
                    f"（人均 {visit_stats['avg_visits']}，中位数 {visit_stats['median_visits']}）"
                ),
                detail=(
                    f"其中到馆 ≥100 次的 {visit_stats['heavy_readers']:,} 人，"
                    f"从未到馆的 {visit_stats['never_visited']:,} 人。"
                    "人均与中位数差距越大，说明使用越集中在少数重度读者身上 —— "
                    "这也是「空间服务如何触达低频用户」的切入点。"
                ),
                evidence={**visit_stats, "by_gate": gate_by_gate, "top_departments": gate_by_department},
            )
        )

    # ---- 7) 备考群体 ----
    if exam_stats and exam_stats.get("registrations"):
        by_type = exam_stats.get("by_type") or []
        top = by_type[0] if by_type else None
        repeats = exam_stats.get("repeat_students", 0)
        students = exam_stats.get("students", 0)
        share = exam_stats.get("repeat_share", 0.0)
        years = exam_stats.get("by_year") or []
        peak_year = max(years, key=lambda y: y["count"]) if years else None
        drafts.append(
            SpaceInsightDraft(
                kind="exam_prep",
                severity="medium",
                title=(
                    f"备考联盟 {exam_stats['registrations']:,} 条登记 / {students:,} 名学生"
                    + (f"，{top['type']} 占 {top['count'] / exam_stats['registrations']:.0%}" if top else "")
                ),
                detail=(
                    ("登记类型：" + "、".join(f"{t['type']} {t['count']:,}" for t in by_type[:4]) + "。")
                    if by_type
                    else ""
                )
                + (
                    f"其中 {repeats:,} 人（{share:.0%}）登记了不止一次，"
                    "说明相当一部分人是**连续多个学期**备考 —— 他们要的是能长期固定的座位，"
                    "而现有座位是 3 小时时段制，每 3 小时要重新抢一次。"
                    "建议在备考高峰学期划出固定的备考专区，用学期制而非时段制分配。"
                )
                + (
                    f"登记量最高的是 {peak_year['year']} 年（{peak_year['count']:,} 条）。"
                    if peak_year
                    else ""
                ),
                evidence={"exam_stats": exam_stats},
            )
        )

    return drafts[:MAX_INSIGHTS]


async def analyze_space_usage(session: AsyncSession, *, persist: bool = True) -> list[SpaceInsightDraft]:
    """Analyse the space datasets. Reads only aggregates — never the full tables."""
    drafts = build_space_insights(
        seat_by_area=await _seat_by_area(session),
        seat_by_floor=await _seat_by_floor(session),
        seat_by_slot=await _seat_by_slot(session),
        seat_status=await _seat_status_mix(session),
        gate_by_hour=await _gate_by_hour(session),
        gate_by_gate=await _gate_by_gate(session),
        gate_by_department=await _gate_by_department(session),
        room_usage=await _room_usage(session),
        visit_stats=await _visit_stats(session),
        exam_stats=await _exam_stats(session),
    )

    if persist:
        await session.execute(delete(SpaceInsight))
        for draft in drafts:
            session.add(
                SpaceInsight(
                    kind=draft.kind,
                    severity=draft.severity,
                    title=draft.title,
                    detail=draft.detail,
                    evidence=draft.evidence,
                )
            )
        await session.commit()

    return drafts


async def load_persisted_insights(session: AsyncSession) -> list[SpaceInsight]:
    result = await session.execute(select(SpaceInsight).order_by(SpaceInsight.severity, SpaceInsight.id))
    return list(result.scalars().all())


async def overview_counts(session: AsyncSession) -> dict:
    """Row counts for the space dashboard header. Each is a scalar COUNT."""
    seats = (await session.execute(select(func.count(SeatReservation.id)))).scalar() or 0
    rooms = (await session.execute(select(func.count(StudyRoomReservation.id)))).scalar() or 0
    gate = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
    readers = (await session.execute(select(func.count(GateVisitCount.id)))).scalar() or 0
    exam = (await session.execute(select(func.count(ExamPrepRegistration.id)))).scalar() or 0
    return {"seats": seats, "rooms": rooms, "gate": gate, "readers": readers, "exam": exam}


def iter_exam_rows(path: Path) -> Iterator[dict]:
    """备考联盟「预约登记」表（17,670 条）。

    另一张 Sheet1 是它的严格子集，只是多了学期代码，所以**不在这里产出记录** ——
    两张都导会重复计数。`load_exam_term_codes` 单独读取学期代码用于补充字段。
    """
    rows = _xlsx_rows(path, sheet="预约登记", header_row=1)
    header = [_clean(v) for v in next(rows, ())]
    index = {name: i for i, name in enumerate(header) if name}
    for row in rows:
        if not any(row):
            continue
        student = _clean(_cell(row, index, "学号"))
        if not student:
            continue
        yield {
            "student_id": student[:40],
            "prep_type": _clean(_cell(row, index, "备考类型"))[:30],
            "grade": _clean(_cell(row, index, "年级"))[:20],
            "enroll_year": _clean(_cell(row, index, "入学年份"))[:10],
            "graduate_year": _clean(_cell(row, index, "毕业年份"))[:10],
            "gender": _clean(_cell(row, index, "性别"))[:4],
            "registered_at": parse_datetime(_cell(row, index, "预约时间")),
        }


def load_exam_term_codes(path: Path) -> dict[tuple[str, str], str]:
    """``(学号, 时间)`` → 学期代码。Sheet1 只用来补这个字段。"""
    out: dict[tuple[str, str], str] = {}
    rows = _xlsx_rows(path, sheet="Sheet1", header_row=1)
    for row in rows:
        if not row or len(row) < 7:
            continue
        term, student, _kind = _clean(row[0]), _clean(row[1]), _clean(row[2])
        when = parse_datetime(row[6])
        if student and when:
            out[(student, when.isoformat())] = term[:20]
    return out


async def import_exam_prep(session_factory, path: Path) -> int:
    """Import the exam-prep register, enriched with term codes where available."""
    terms = await asyncio.to_thread(load_exam_term_codes, path)
    rows = []
    for row in iter_exam_rows(path):
        when = row.get("registered_at")
        row["term_code"] = terms.get((row["student_id"], when.isoformat()), "") if when else ""
        rows.append(row)
    return await _replace_dataset(session_factory, ExamPrepRegistration, rows)


async def _exam_stats(session: AsyncSession) -> dict:
    """备考群体的规模与构成。全部是聚合值。"""
    total = (await session.execute(select(func.count(ExamPrepRegistration.id)))).scalar() or 0
    if not total:
        return {"registrations": 0}

    students = (
        await session.execute(select(func.count(func.distinct(ExamPrepRegistration.student_id))))
    ).scalar() or 0

    by_type = (
        await session.execute(
            select(ExamPrepRegistration.prep_type, func.count(ExamPrepRegistration.id))
            .where(ExamPrepRegistration.prep_type != "")
            .group_by(ExamPrepRegistration.prep_type)
            .order_by(func.count(ExamPrepRegistration.id).desc())
        )
    ).all()

    by_gender = (
        await session.execute(
            select(ExamPrepRegistration.gender, func.count(ExamPrepRegistration.id))
            .where(ExamPrepRegistration.gender != "")
            .group_by(ExamPrepRegistration.gender)
        )
    ).all()

    # Registrations per calendar year — the shape of exam-prep demand over time.
    year = func.strftime("%Y", ExamPrepRegistration.registered_at)
    by_year = (
        await session.execute(
            select(year, func.count(ExamPrepRegistration.id))
            .where(ExamPrepRegistration.registered_at.is_not(None))
            .group_by(year)
            .order_by(year)
        )
    ).all()

    # Students registering more than once are the long-haul group: they need a seat
    # for consecutive terms, which the 3-hour slot system does not serve well.
    repeats = (
        await session.execute(
            select(func.count()).select_from(
                select(ExamPrepRegistration.student_id)
                .group_by(ExamPrepRegistration.student_id)
                .having(func.count(ExamPrepRegistration.id) > 1)
                .subquery()
            )
        )
    ).scalar() or 0

    span = (
        await session.execute(
            select(
                func.min(ExamPrepRegistration.registered_at),
                func.max(ExamPrepRegistration.registered_at),
            )
        )
    ).one()

    return {
        "registrations": total,
        "students": students,
        "repeat_students": repeats,
        "repeat_share": round(repeats / max(students, 1), 4),
        "by_type": [{"type": t, "count": n} for t, n in by_type],
        "by_gender": [{"gender": g, "count": n} for g, n in by_gender],
        "by_year": [{"year": y, "count": n} for y, n in by_year if y],
        "span_from": str(span[0]) if span[0] else None,
        "span_to": str(span[1]) if span[1] else None,
    }


async def build_analysis_facts(session: AsyncSession) -> dict:
    """Assemble the deterministic facts the AI interpretation layer writes about.

    Every number here comes from SQL aggregation — the LLM never computes. That is
    what makes the interpretation layer safe to put on a page: if the model invents a
    figure, `analysis_service.verify_citations` can catch it, because the complete set
    of legitimate numbers is exactly this payload.

    Only aggregate distributions are exported. The reader ids in these tables are
    anonymised placeholders, so nothing here is, or could be, about an individual.
    """
    counts = await overview_counts(session)
    return {
        "scope_note": (
            "历史快照数据（座位预约 2022 年、研讨室 2018 年起、门禁 2024 年），不是实时数据。"
            "所有数字均为分布级聚合，不含个人信息。"
        ),
        "dataset": counts,
        "gate_by_hour": await _gate_by_hour(session),
        "gate_by_gate": await _gate_by_gate(session),
        "gate_by_department": await _gate_by_department(session, limit=10),
        "visit_stats": await _visit_stats(session),
        "exam_prep": await _exam_stats(session),
        "seat_by_area": await _seat_by_area(session),
        "seat_by_floor": await _seat_by_floor(session),
        "seat_by_slot": await _seat_by_slot(session),
        "seat_status_mix": await _seat_status_mix(session),
        "room_usage": await _room_usage(session),
        "thresholds": {
            "peak_hour_ratio": PEAK_HOUR_RATIO,
            "quiet_hour_ratio": QUIET_HOUR_RATIO,
            "area_imbalance_ratio": AREA_IMBALANCE_RATIO,
            "area_negligible_share": AREA_NEGLIGIBLE_SHARE,
            "timeout_rate_alert": TIMEOUT_RATE_ALERT,
            "release_rate_alert": RELEASE_RATE_ALERT,
            "room_underused_share": ROOM_UNDERUSED_SHARE,
        },
    }


_SPACE_INSTRUCTION = (
    "下面是某高校图书馆的空间使用统计。请解读它，用于指导空间改造与服务排班。"
    "重点关注：入馆人流的时段结构、座位资源的区域失衡、预约纪律（超时与爽约）、"
    "研讨室利用率，以及这些指标之间的关联。建议要具体到本馆的这些数字。"
)


__all__ = [
    "GateAccess",
    "SpaceInsightDraft",
    "analyze_space_usage",
    "build_analysis_facts",
    "build_space_insights",
    "import_gate_accesses",
    "import_gate_visit_counts",
    "import_seat_reservations",
    "import_study_rooms",
    "iter_gate_rows",
    "iter_room_rows",
    "iter_seat_rows",
    "iter_visit_rows",
    "load_persisted_insights",
    "overview_counts",
    "parse_date",
    "parse_datetime",
    "parse_member_count",
]

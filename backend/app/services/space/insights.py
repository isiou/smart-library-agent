"""空间领域分布洞察与分析事实生成"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    ExamPrepRegistration,
    GateAccess,
    GateVisitCount,
    SeatReservation,
    SpaceInsight,
    StudyRoomReservation,
)
from app.services.space.common import (
    AREA_IMBALANCE_RATIO,
    AREA_NEGLIGIBLE_SHARE,
    HEAVY_READER_VISITS,
    MAX_INSIGHTS,
    PEAK_HOUR_RATIO,
    QUIET_HOUR_RATIO,
    RELEASE_RATE_ALERT,
    ROOM_UNDERUSED_SHARE,
    TIMEOUT_RATE_ALERT,
)
from app.services.space.exam import _exam_stats
from app.utils.sql import severity_rank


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
            .where(
                SeatReservation.time_slot.is_not(None), SeatReservation.time_slot != ""
            )
            .group_by(SeatReservation.time_slot)
            .order_by(SeatReservation.time_slot)
        )
    ).all()
    return [{"slot": s, "count": c} for s, c in rows]


async def _seat_status_mix(session: AsyncSession) -> dict[str, int]:
    rows = (
        await session.execute(
            select(SeatReservation.status, func.count(SeatReservation.id)).group_by(
                SeatReservation.status
            )
        )
    ).all()
    return {status or "未知": count for status, count in rows}


async def _gate_by_hour(session: AsyncSession) -> list[dict]:
    """按小时统计入馆次数"""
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
    """统计院系分布与覆盖率"""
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
        # 将明细差额标注为未列出院系而非数据缺失
        "other_departments_records": total_records - listed_count,
        "truncated": len(rows) > len(listed),
    }


async def _room_usage(session: AsyncSession) -> list[dict]:
    """统计研讨室预约与到组人数"""
    rows = (
        await session.execute(
            select(
                StudyRoomReservation.room,
                func.count(StudyRoomReservation.id),
                func.avg(StudyRoomReservation.member_count),
            )
            .where(
                StudyRoomReservation.room.is_not(None), StudyRoomReservation.room != ""
            )
            .group_by(StudyRoomReservation.room)
            .order_by(func.count(StudyRoomReservation.id).desc())
        )
    ).all()
    return [
        {"room": r, "bookings": c, "avg_members": round(float(avg or 0), 1)}
        for r, c, avg in rows
    ]


async def _visit_stats(session: AsyncSession) -> dict:
    """统计到馆频次结构"""
    total = (await session.execute(select(func.count(GateVisitCount.id)))).scalar() or 0
    if not total:
        return {"readers": 0}
    total_visits = (
        await session.execute(select(func.sum(GateVisitCount.visit_count)))
    ).scalar() or 0
    median = (
        await session.execute(
            select(GateVisitCount.visit_count)
            .order_by(GateVisitCount.visit_count)
            .offset(total // 2)
            .limit(1)
        )
    ).scalar() or 0
    heavy = (
        await session.execute(
            select(func.count(GateVisitCount.id)).where(
                GateVisitCount.visit_count >= HEAVY_READER_VISITS
            )
        )
    ).scalar() or 0
    zero = (
        await session.execute(
            select(func.count(GateVisitCount.id)).where(GateVisitCount.visit_count == 0)
        )
    ).scalar() or 0
    return {
        "readers": total,
        "total_visits": int(total_visits),
        "median_visits": int(median),
        "heavy_readers": heavy,
        "never_visited": zero,
        "avg_visits": round(total_visits / total, 1) if total else 0,
    }


# 聚合结果到洞察的纯函数转换


def build_space_insights(
    *,
    seat_by_area: list[dict],
    seat_by_slot: list[dict],
    seat_status: dict[str, int],
    gate_by_hour: list[dict],
    gate_by_gate: list[dict],
    gate_by_department: dict,
    room_usage: list[dict],
    visit_stats: dict,
    exam_stats: dict | None = None,
) -> list[SpaceInsightDraft]:
    """将聚合结果转换为洞察草稿"""
    drafts: list[SpaceInsightDraft] = []

    # 入馆高峰时段
    total_access = sum(h["count"] for h in gate_by_hour)
    if total_access:
        busiest = max(gate_by_hour, key=lambda h: h["count"])
        # 高峰按最忙小时的相对占比判定
        # 固定比例会使整条洞察静默消失
        peaks = [
            h for h in gate_by_hour if h["count"] >= busiest["count"] * PEAK_HOUR_RATIO
        ]
        # 证据按小时取最小与最大值而非按计数取首尾
        # 按计数取首尾会在多峰时产生错误区间
        peaks.sort(key=lambda h: h["count"], reverse=True)
        peak_hours = sorted(int(h["hour"]) for h in peaks)
        quiet = [
            h for h in gate_by_hour if h["count"] <= busiest["count"] * QUIET_HOUR_RATIO
        ]
        if peaks:
            span = f"{peak_hours[0]:02d}:00–{peak_hours[-1] + 1:02d}:00"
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
                        + "、".join(
                            f"{h['hour']}:00（{h['count']:,}）" for h in peaks[:6]
                        )
                        + "。建议在这些时段增开通道或加派引导，把需要排队的事务"
                        "（借还、办证、咨询）引导到低谷时段"
                        + (
                            "："
                            + "、".join(f"{h['hour']}:00" for h in quiet[:4])
                            + "。"
                            if quiet
                            else "。"
                        )
                    ),
                    evidence={
                        "peak_hours": peaks[:8],
                        "quiet_hours": quiet[:8],
                        "busiest": busiest,
                        "total": total_access,
                    },
                )
            )

    # 区域分布失衡
    if len(seat_by_area) >= 2:
        total_seat_area = sum(a["count"] for a in seat_by_area)
        hottest, coldest = seat_by_area[0], seat_by_area[-1]
        coldest_share = coldest["count"] / max(total_seat_area, 1)
        ratio = hottest["count"] / max(coldest["count"], 1)
        if coldest_share < AREA_NEGLIGIBLE_SHARE:
            # 极低样本区域更可能并非自习区
            # 不输出会误导决策的倍数结论
            drafts.append(
                SpaceInsightDraft(
                    kind="area_imbalance",
                    severity="info",
                    title=f"{coldest['area']}区几乎没有座位预约（{coldest['count']:,} 次，占 {coldest_share:.2%}）",
                    detail=(
                        "各区域预约量："
                        + "、".join(
                            f"{a['area']}区 {a['count']:,}" for a in seat_by_area
                        )
                        + f"。{coldest['area']}区的量级说明它大概率不是自习座位区"
                        "（可能是服务台、展区或非预约区域），因此不应按「冷门区域」去改造。"
                        f"真正需要关注的是{hottest['area']}区与其他自习区的落差。"
                    ),
                    evidence={
                        "by_area": seat_by_area,
                        "coldest_share": round(coldest_share, 5),
                    },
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

    # 时段需求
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

    # 超时与爽约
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
                    severity=(
                        "medium" if max(timeout_rate, release_rate) < 0.1 else "high"
                    ),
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

    # 研讨室利用
    if room_usage:
        bookings = [r["bookings"] for r in room_usage]
        avg = sum(bookings) / len(bookings)
        underused = [
            r for r in room_usage if r["bookings"] < avg * ROOM_UNDERUSED_SHARE
        ]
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

    # 到馆频次结构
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
                    f"其中到馆 ≥{HEAVY_READER_VISITS} 次的 {visit_stats['heavy_readers']:,} 人，"
                    f"从未到馆的 {visit_stats['never_visited']:,} 人。"
                    "人均与中位数差距越大，说明使用越集中在少数重度读者身上 —— "
                    "这也是「空间服务如何触达低频用户」的切入点。"
                ),
                evidence={
                    **visit_stats,
                    "by_gate": gate_by_gate,
                    "top_departments": gate_by_department,
                },
            )
        )

    # 备考群体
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
                    + (
                        f"，{top['type']} 占 {top['count'] / exam_stats['registrations']:.0%}"
                        if top
                        else ""
                    )
                ),
                detail=(
                    (
                        "登记类型："
                        + "、".join(f"{t['type']} {t['count']:,}" for t in by_type[:4])
                        + "。"
                    )
                    if by_type
                    else ""
                )
                + (
                    f"其中 {repeats:,} 人（{share:.0%}）登记了不止一次，"
                    "说明相当一部分人是连续多个学期备考 —— 他们要的是能长期固定的座位，"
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


async def analyze_space_usage(
    session: AsyncSession, *, persist: bool = True
) -> list[SpaceInsightDraft]:
    """分析空间数据集的聚合结果"""
    drafts = build_space_insights(
        seat_by_area=await _seat_by_area(session),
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
    # 按严重级别映射排序而非字典序
    result = await session.execute(
        select(SpaceInsight).order_by(
            severity_rank(SpaceInsight.severity), SpaceInsight.id
        )
    )
    return list(result.scalars().all())


async def overview_counts(session: AsyncSession) -> dict:
    """统计各数据表行数"""
    seats = (
        await session.execute(select(func.count(SeatReservation.id)))
    ).scalar() or 0
    rooms = (
        await session.execute(select(func.count(StudyRoomReservation.id)))
    ).scalar() or 0
    gate = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
    readers = (
        await session.execute(select(func.count(GateVisitCount.id)))
    ).scalar() or 0
    exam = (
        await session.execute(select(func.count(ExamPrepRegistration.id)))
    ).scalar() or 0
    return {
        "seats": seats,
        "rooms": rooms,
        "gate": gate,
        "readers": readers,
        "exam": exam,
    }


async def build_analysis_facts(session: AsyncSession) -> dict:
    """组装供 AI 解读使用的确定性事实"""
    counts = await overview_counts(session)
    return {
        "scope_note": (
            "数据来源：座位预约、研讨室预约与门禁记录；均为聚合统计，不含个人信息。"
        ),
        "dataset": counts,
        "gate_by_hour": await _gate_by_hour(session),
        "gate_by_gate": await _gate_by_gate(session),
        "gate_by_department": await _gate_by_department(session),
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

"""空间领域座位研讨室门禁与到馆数据导入"""

from __future__ import annotations

import csv
from collections.abc import Iterator
from pathlib import Path

from app.database.models import (
    GateAccess,
    GateVisitCount,
    SeatReservation,
    StudyRoomReservation,
)
from app.services.space.common import (
    _cell,
    _clean,
    _replace_dataset,
    _xlsx_rows,
    parse_date,
    parse_datetime,
    parse_member_count,
)


def iter_seat_rows(path: Path) -> Iterator[dict]:
    """解析座位预约数据

    Args:
        path: 路径参数
    """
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


def iter_room_rows(path: Path) -> Iterator[dict]:
    """解析研讨室预约数据

    Args:
        path: 路径参数
    """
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
    """解析门禁刷卡数据

    Args:
        path: 路径参数
    """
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
    """解析门禁入馆人次数据

    Args:
        path: 路径参数
    """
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


async def import_seat_reservations(session_factory, path: Path) -> int:
    """导入seatreservations信息

    Args:
        session_factory: 参数值
        path: 路径参数

    Returns:
        整数结果
    """
    return await _replace_dataset(session_factory, SeatReservation, iter_seat_rows(path))


async def import_study_rooms(session_factory, path: Path) -> int:
    """导入studyrooms信息

    Args:
        session_factory: 参数值
        path: 路径参数

    Returns:
        整数结果
    """
    return await _replace_dataset(session_factory, StudyRoomReservation, iter_room_rows(path))


async def import_gate_accesses(session_factory, path: Path) -> int:
    """导入gateaccesses信息

    Args:
        session_factory: 参数值
        path: 路径参数

    Returns:
        整数结果
    """
    return await _replace_dataset(session_factory, GateAccess, iter_gate_rows(path))


async def import_gate_visit_counts(session_factory, path: Path) -> int:
    """导入gatevisit统计信息

    Args:
        session_factory: 参数值
        path: 路径参数

    Returns:
        整数结果
    """
    return await _replace_dataset(session_factory, GateVisitCount, iter_visit_rows(path))

"""空间领域实现：座位、研讨室、门禁与到馆人次的解析入库。

原模块的长说明见 `app.services.space_service`。

数据源是图书馆开放数据的 5 份空间类数据集：

  - 座位预约.csv：49,466 行，楼层 / 区域 / 座位号 / 时段 / 状态；
  - 研讨室预约.xlsx：17,430 行，研讨室 / 时段 / 组员 / 日期；
  - 门禁刷卡.xlsx：168,068 行，时间戳（毫秒）/ 通道 / 院系 / 性别；
  - 门禁入馆人次.xlsx：56,817 行，读者 / 院系 / 累计到馆次数；
  - 备考联盟登记.xlsx：17,670 行，备考类型 / 年级 / 学期代码 / 登记时间。

只做分布级结论。开放数据里的读者标识是匿名化占位值：56,817 行只有 5,183 个唯一 ID
（复用 11 倍），其中 78.1% 对应多个院系，所以「某位读者」的任何结论都不可信。
空间数据天然是分布级的 —— 真正要回答的是「哪个区域最挤」「哪个时段是高峰」
「哪个院系来得最多」，聚合到楼层/区域/时段/院系之后这些结论是可靠的，
也正是空间改造决策需要的。因此本模块只产出聚合结论，不产出任何面向个人的推荐。

性能约束：门禁刷卡 168,068 行、座位预约 49,466 行，所有分析必须下推到 SQL 聚合，
结果集恒定小（楼层数不超过 5、时段数不超过 3、院系数不超过 30、小时数固定 24）。
整表读进 Python 会占满内存并锁死数据库；失败模式见 `AGENTS.md` 的 [绊线] 条目。
"""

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


async def import_seat_reservations(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, SeatReservation, iter_seat_rows(path))


async def import_study_rooms(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, StudyRoomReservation, iter_room_rows(path))


async def import_gate_accesses(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, GateAccess, iter_gate_rows(path))


async def import_gate_visit_counts(session_factory, path: Path) -> int:
    return await _replace_dataset(session_factory, GateVisitCount, iter_visit_rows(path))

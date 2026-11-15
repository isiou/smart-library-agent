"""空间领域实现：备考联盟数据导入与统计。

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

import asyncio
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    ExamPrepRegistration,
)
from app.services.space.common import (
    _cell,
    _clean,
    _replace_dataset,
    _xlsx_rows,
    parse_datetime,
)


def iter_exam_rows(path: Path) -> Iterator[dict]:
    """备考联盟「预约登记」表（17,670 条）。

    另一张 Sheet1 是它的严格子集，只是多了学期代码，所以不在这里产出记录 ——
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
    """`(学号, 时间)` -> 学期代码。Sheet1 只用来补这个字段。"""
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
    """导入备考联盟登记表，可用时用学期代码补字段。"""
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

    # 按自然年统计登记量 —— 备考需求随时间的形状。
    year = func.strftime("%Y", ExamPrepRegistration.registered_at)
    by_year = (
        await session.execute(
            select(year, func.count(ExamPrepRegistration.id))
            .where(ExamPrepRegistration.registered_at.is_not(None))
            .group_by(year)
            .order_by(year)
        )
    ).all()

    # 登记不止一次的是长线群体：他们需要跨学期固定的座位，而 3 小时时段制服务不好这一点。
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

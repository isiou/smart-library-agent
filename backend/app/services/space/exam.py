"""空间领域备考联盟数据导入与统计"""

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
    """解析备考联盟预约登记表

    Args:
        path: 路径参数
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
    """按学号与时间查学期代码

    Args:
        path: 路径参数

    Returns:
        处理结果
    """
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
    """导入备考联盟登记数据

    Args:
        session_factory: 参数值
        path: 路径参数

    Returns:
        整数结果
    """
    terms = await asyncio.to_thread(load_exam_term_codes, path)
    rows = []
    for row in iter_exam_rows(path):
        when = row.get("registered_at")
        row["term_code"] = terms.get((row["student_id"], when.isoformat()), "") if when else ""
        rows.append(row)
    return await _replace_dataset(session_factory, ExamPrepRegistration, rows)


async def _exam_stats(session: AsyncSession) -> dict:
    """统计备考群体规模与构成"""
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

    # 按自然年统计登记量分布
    year = func.strftime("%Y", ExamPrepRegistration.registered_at)
    by_year = (
        await session.execute(
            select(year, func.count(ExamPrepRegistration.id))
            .where(ExamPrepRegistration.registered_at.is_not(None))
            .group_by(year)
            .order_by(year)
        )
    ).all()

    # 多次登记者视为需要跨学期固定座位的长线群体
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

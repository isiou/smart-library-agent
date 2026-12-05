"""空间领域共享常量、单元格解析与整表替换"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


PEAK_HOUR_RATIO = 0.7  # 判定高峰时段的最忙小时占比阈值
QUIET_HOUR_RATIO = 0.15  # 判定低谷时段的最忙小时占比阈值
AREA_IMBALANCE_RATIO = 2.0  # 判定区域分布失衡的冷热区倍数阈值
# 冷区占比下限，低于此值改判为非自习区
# 冷区过低时不输出误导性倍数结论
AREA_NEGLIGIBLE_SHARE = 0.01
TIMEOUT_RATE_ALERT = 0.05  # 触发提示的超时签退率阈值
RELEASE_RATE_ALERT = 0.03  # 触发提示的爽约率阈值
ROOM_UNDERUSED_SHARE = 0.5  # 判定研讨室低效的使用量均值占比阈值
# 判定重度读者的累计到馆次数阈值
# 重度读者阈值须与统计与文案保持一致
HEAVY_READER_VISITS = 100
MAX_INSIGHTS = 8

BATCH_SIZE = 2000


def _clean(value: Any) -> str:
    """规整单元格文本"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value).strip().strip("\t").strip()


def parse_datetime(value: Any) -> datetime | None:
    """解析数据集中混杂的日期格式

    Args:
        value: 参数值

    Returns:
        处理结果
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = _clean(value)
    if not text:
        return None
    # 舍弃亚秒部分以统一解析行为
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
    """解析日期信息

    Args:
        value: 参数值

    Returns:
        处理结果
    """
    parsed = parse_datetime(value)
    return parsed.date() if parsed else None


def parse_member_count(members: Any) -> int:
    """计算研讨室预约的到组人数

    Args:
        members: 参数值

    Returns:
        整数结果
    """
    text = _clean(members)
    if not text:
        return 1
    parts = [p.strip() for p in text.replace("，", ",").split(",") if p.strip()]
    return len(parts) + 1


def _xlsx_rows(path: Path, sheet: str | None = None, header_row: int = 1) -> Iterator[tuple]:
    """逐行产出工作表数据行"""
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
    """按列名从行元组取单元格"""
    i = index.get(name)
    return row[i] if i is not None and i < len(row) else None


async def _replace_dataset(
    session_factory: async_sessionmaker[AsyncSession],
    model,
    rows: Iterable[dict],
) -> int:
    """在同一事务内清空并写入数据集"""
    total = 0
    async with session_factory() as session:
        try:
            await session.execute(delete(model))
            batch: list[dict] = []
            for row in rows:
                batch.append(row)
                if len(batch) >= BATCH_SIZE:
                    await session.execute(model.__table__.insert(), batch)
                    await session.flush()
                    total += len(batch)
                    batch = []
            if batch:
                await session.execute(model.__table__.insert(), batch)
                await session.flush()
                total += len(batch)
            await session.commit()
            return total
        except Exception:
            await session.rollback()
            raise

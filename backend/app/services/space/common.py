"""空间领域实现：共享常量、单元格解析与整表替换。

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

from collections.abc import Iterable, Iterator
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


PEAK_HOUR_RATIO = 0.7  # 达到最忙小时 70% 的时段算高峰
QUIET_HOUR_RATIO = 0.15  # 低于最忙小时 15% 的时段算低谷（可考虑他用）
AREA_IMBALANCE_RATIO = 2.0  # 最热区域 / 最冷区域 >2 倍视为分布失衡
# 冷区占比低于此值时，更可能是「该区域本来就不是自习区」而非「无人使用」，
# 结论要换成后者，不能给出误导性的「413 倍」。
AREA_NEGLIGIBLE_SHARE = 0.01
TIMEOUT_RATE_ALERT = 0.05  # 超时签退率 >5% 需要提示
RELEASE_RATE_ALERT = 0.03  # 预约后释放（未到）率 >3% 需要提示
ROOM_UNDERUSED_SHARE = 0.5  # 房间使用量低于均值 50% 视为低效
# 累计到馆次数达到此值即视为「重度读者」。_visit_stats 用它数人数，结论正文里也引用
# 同一个值，两处必须一致。
HEAVY_READER_VISITS = 100
MAX_INSIGHTS = 8

BATCH_SIZE = 2000


def _clean(value: Any) -> str:
    """规整单元格：座位 CSV 的学号带尾随制表符。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value).strip().strip("\t").strip()


def parse_datetime(value: Any) -> datetime | None:
    """解析这份数据里混杂的几种日期格式。

    座位 CSV 用 `2022/3/16 9:52`，门禁刷卡用 `2024-12-31 22:54:16.710`，研讨室
    预约用 `2018-01-07`。解析不出返回 None 而不抛异常：一个坏单元格不能中断 16.8
    万行的导入。
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = _clean(value)
    if not text:
        return None
    # 去掉亚秒部分：strptime 的 %f 在各版本上行为不一致。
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


def _xlsx_rows(path: Path, sheet: str | None = None, header_row: int = 1) -> Iterator[tuple]:
    """逐行产出 xlsx 工作表的数据行。

    `header_row` 用于跳过被合并的伪表头：研讨室表第 1 行是「预约记录」，
    真实表头在第 2 行。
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
    """按列名从「表头索引 + 行元组」里取一个单元格。

    刻意做成模块级函数并显式接收 `row`。在循环里定义闭包 `def cell(name)` 会触发
    ruff 的 B023，而且那是真实的隐患：闭包最终被调用时看到的是当时 `row` 恰好持有的
    值，而不是它定义时那一行。
    """
    i = index.get(name)
    return row[i] if i is not None and i < len(row) else None


async def _replace_dataset(
    session_factory: async_sessionmaker[AsyncSession],
    model,
    rows: Iterable[dict],
) -> int:
    """在同一事务里清空并写入 —— 数据集是独立快照，失败时必须保留旧表。

    分批 flush 而不 commit，既限制单次 INSERT 的语句大小，又保证删除与插入
    要么同时生效、要么同时回滚。
    """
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

"""全系统时间基准：UTC+8 北京时间。

SQLite 的 DateTime 列不保留时区，因此数据库统一存北京时间墙钟（naive）。
对外 API 一律用 `as_local_iso()` 附加 `+08:00`；前端固定按 Asia/Shanghai 展示。
活动起止、最新消息运行记录、空间与借阅业务时间本来就是北京时间，不要再叠加时区
转换；系统元数据（created_at / updated_at 等）也由这里统一生成。
"""

from datetime import datetime, timedelta, timezone


BEIJING_TZ = timezone(timedelta(hours=8))


def now_local_naive() -> datetime:
    """当前北京时间，去掉时区，供数据库 DateTime 列直接写入。"""
    return datetime.now(BEIJING_TZ).replace(tzinfo=None)


def normalize_local_naive(value: datetime | None) -> datetime | None:
    """把带时区的时间换算成北京时间墙钟；naive 值视为已经是北京时间。"""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(BEIJING_TZ).replace(tzinfo=None)


def as_local_aware(value: datetime | None) -> datetime | None:
    """给北京时间墙钟附加 +08:00；用于 Pydantic 的 datetime 字段。"""
    if value is None:
        return None
    return value.replace(tzinfo=BEIJING_TZ) if value.tzinfo is None else value.astimezone(BEIJING_TZ)


def as_local_iso(value: datetime | None) -> str | None:
    """输出带 +08:00 的 ISO 时间；所有对外的 datetime 字符串都经这里。"""
    aware = as_local_aware(value)
    return aware.isoformat() if aware else None


def now_local_iso() -> str:
    """当前北京时间的 ISO 字符串，固定带 +08:00。"""
    return as_local_iso(now_local_naive()) or ""

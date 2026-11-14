"""全系统时间基准：UTC+8 北京时间，数据库统一存 naive 墙钟，对外字符串一律附加 `+08:00`。"""

from datetime import datetime, timedelta, timezone


BEIJING_TZ = timezone(timedelta(hours=8))


def now_local_naive() -> datetime:
    """当前北京时间，去掉时区，供数据库 DateTime 列直接写入。"""
    return datetime.now(BEIJING_TZ).replace(tzinfo=None)


def normalize_local_naive(value: datetime | None) -> datetime | None:
    """把带时区的时间换算成北京时间墙钟；naive 值视为已经是北京时间。

    Args:
        value: 待换算的时间，None 原样返回。
    """
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(BEIJING_TZ).replace(tzinfo=None)


def as_local_aware(value: datetime | None) -> datetime | None:
    """给北京时间墙钟附加 +08:00，用于 Pydantic 的 datetime 字段。

    Args:
        value: 北京时间墙钟或带时区的时间，None 原样返回。
    """
    if value is None:
        return None
    return value.replace(tzinfo=BEIJING_TZ) if value.tzinfo is None else value.astimezone(BEIJING_TZ)


def as_local_iso(value: datetime | None) -> str | None:
    """输出带 +08:00 的 ISO 时间，所有对外的 datetime 字符串都经这里。

    Args:
        value: 待输出的时间，None 返回 None。
    """
    aware = as_local_aware(value)
    return aware.isoformat() if aware else None


def now_local_iso() -> str:
    """当前北京时间的 ISO 字符串，固定带 +08:00。"""
    return as_local_iso(now_local_naive()) or ""

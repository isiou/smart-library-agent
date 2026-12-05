"""北京时间（UTC+8）墙钟转换与 ISO 序列化工具"""

from datetime import datetime, timedelta, timezone


BEIJING_TZ = timezone(timedelta(hours=8))


def now_local_naive() -> datetime:
    """返回当前北京时间无时区墙钟时间

    Returns:
        处理结果
    """
    return datetime.now(BEIJING_TZ).replace(tzinfo=None)


def normalize_local_naive(value: datetime | None) -> datetime | None:
    """将时间对象转换为北京时间无时区墙钟时间

    Args:
        value: 待转换的时间对象

    Returns:
        处理结果
    """
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(BEIJING_TZ).replace(tzinfo=None)


def as_local_aware(value: datetime | None) -> datetime | None:
    """将时间对象附加 +08:00 时区信息

    Args:
        value: 待转换的时间对象

    Returns:
        处理结果
    """
    if value is None:
        return None
    return value.replace(tzinfo=BEIJING_TZ) if value.tzinfo is None else value.astimezone(BEIJING_TZ)


def as_local_iso(value: datetime | None) -> str | None:
    """将时间对象格式化为带 +08:00 偏移的 ISO 字符串

    Args:
        value: 待格式化的时间对象

    Returns:
        处理结果
    """
    aware = as_local_aware(value)
    return aware.isoformat() if aware else None


def now_local_iso() -> str:
    """返回当前北京时间的带时区 ISO 字符串

    Returns:
        文本结果
    """
    return as_local_iso(now_local_naive()) or ""

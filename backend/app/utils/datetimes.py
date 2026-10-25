"""时间边界：活动按本地墙钟存储，聊天与元数据按 UTC 存储。

SQLite 的 DateTime 列不保留时区，库里同时存在两种 naive 值：

- 活动 `start_at` / `end_at`：管理员用 `datetime-local` 录入、AI 从正文抽取，
  语义是 Asia/Shanghai 的本地墙钟；
- `created_at` / `updated_at` / `refined_at`：`func.now()` 或 `datetime.now(UTC)`，
  语义是 UTC。

所以不能给所有 naive 值套同一个时区。这里按字段来源分别附加：
活动时间用 `as_local_iso()`，元数据用 `as_utc_iso()`。
"""

from datetime import UTC, datetime, timedelta, timezone


BEIJING_TZ = timezone(timedelta(hours=8))


def now_local_naive() -> datetime:
    """当前北京时间，去掉时区，用于与活动时间列直接比较。"""
    return datetime.now(BEIJING_TZ).replace(tzinfo=None)


def normalize_local_naive(value: datetime | None) -> datetime | None:
    """把带时区的时间换算成北京时间墙钟；naive 值原样返回。"""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(BEIJING_TZ).replace(tzinfo=None)


def as_local_aware(value: datetime | None) -> datetime | None:
    """给活动时间附加 +08:00；用于 Pydantic 的 datetime 字段。"""
    if value is None:
        return None
    return value.replace(tzinfo=BEIJING_TZ) if value.tzinfo is None else value.astimezone(BEIJING_TZ)


def as_utc_aware(value: datetime | None) -> datetime | None:
    """给 UTC naive 时间附加时区；用于 Pydantic 的 datetime 字段。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def as_local_iso(value: datetime | None) -> str | None:
    """给活动时间附加 +08:00，让前端按浏览器本地时区显示。"""
    aware = as_local_aware(value)
    return aware.isoformat() if aware else None


def as_utc_iso(value: datetime | None) -> str | None:
    """给 UTC naive 时间附加时区标记，避免前端把 UTC 当成本地墙钟。"""
    aware = as_utc_aware(value)
    return aware.isoformat() if aware else None

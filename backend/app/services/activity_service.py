"""活动中心服务：手动录入与公众号导入/同步共用一张表，抓取内容先入草稿，AI 整理在后台执行。

实现按职责拆到 `activity_common` / `activity_parse` / `activity_query` /
`activity_sync` / `activity_refine`；本模块保留原有导入路径与公开名字。
"""

from __future__ import annotations

from app.services.activity.common import (
    EVIDENCE_FIELDS,
    KINDS,
    MAX_IMPORT_URLS,
    SOURCE_MANUAL,
    SOURCE_WECHAT_IMPORT,
    SOURCE_WECHAT_SYNC,
    STATUSES,
)
from app.services.activity.parsing import (
    extract_activity_fields,
    guess_kind,
    parse_datetime_hint,
    parse_location,
    parse_organizer,
    verify_evidence,
)
from app.services.activity.query import (
    activity_stats,
    create_activity,
    delete_activity,
    get_activity,
    list_activities,
    update_activity,
)
from app.services.activity.refine import (
    _parse_ai_datetime,
    apply_refinement,
    refine_activity,
    refine_many,
    refine_pending,
    schedule_refinement,
)
from app.services.activity.sync import import_from_urls, sync_from_wechat


__all__ = [
    "EVIDENCE_FIELDS",
    "KINDS",
    "MAX_IMPORT_URLS",
    "SOURCE_MANUAL",
    "SOURCE_WECHAT_IMPORT",
    "SOURCE_WECHAT_SYNC",
    "STATUSES",
    "_parse_ai_datetime",
    "activity_stats",
    "apply_refinement",
    "create_activity",
    "delete_activity",
    "extract_activity_fields",
    "get_activity",
    "guess_kind",
    "import_from_urls",
    "list_activities",
    "parse_datetime_hint",
    "parse_location",
    "parse_organizer",
    "refine_activity",
    "refine_many",
    "refine_pending",
    "schedule_refinement",
    "sync_from_wechat",
    "update_activity",
    "verify_evidence",
]

"""活动领域共享常量"""

from __future__ import annotations

import logging


logger = logging.getLogger(__name__)

KINDS = ("讲座", "展览", "读书会", "培训", "竞赛", "其他")
SOURCE_MANUAL = "manual"
SOURCE_WECHAT_IMPORT = "wechat_import"
SOURCE_WECHAT_SYNC = "wechat_sync"
STATUSES = ("draft", "published", "cancelled")

# 单次导入链接数量上限
MAX_IMPORT_URLS = 50

# 证据校验字段清单
EVIDENCE_FIELDS = ("start_at", "end_at", "location", "organizer")

"""活动领域实现：共享常量。"""

from __future__ import annotations

import logging


logger = logging.getLogger(__name__)

KINDS = ("讲座", "展览", "读书会", "培训", "竞赛", "其他")
SOURCE_MANUAL = "manual"
SOURCE_WECHAT_IMPORT = "wechat_import"
SOURCE_WECHAT_SYNC = "wechat_sync"
STATUSES = ("draft", "published", "cancelled")

# 一次最多导入多少条链接。管理员误粘一整个文件时不至于把服务打满。
MAX_IMPORT_URLS = 50

# 证据校验涉及的字段，解析与 AI 整理共用。
EVIDENCE_FIELDS = ("start_at", "end_at", "location", "organizer")

"""空间使用分析服务（大赛四大维度之一：空间）。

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

实现按职责拆到 `space_common` / `space_importer` / `space_exam` / `space_insights`，
本模块保留原有导入路径与公开名字。
"""

from __future__ import annotations

from app.database.models import GateAccess
from app.services.space.common import (
    AREA_IMBALANCE_RATIO,
    AREA_NEGLIGIBLE_SHARE,
    BATCH_SIZE,
    HEAVY_READER_VISITS,
    MAX_INSIGHTS,
    PEAK_HOUR_RATIO,
    QUIET_HOUR_RATIO,
    RELEASE_RATE_ALERT,
    ROOM_UNDERUSED_SHARE,
    TIMEOUT_RATE_ALERT,
    _cell,
    _clean,
    _replace_dataset,
    _xlsx_rows,
    parse_date,
    parse_datetime,
    parse_member_count,
)
from app.services.space.exam import (
    _exam_stats,
    import_exam_prep,
    iter_exam_rows,
    load_exam_term_codes,
)
from app.services.space.importer import (
    import_gate_accesses,
    import_gate_visit_counts,
    import_seat_reservations,
    import_study_rooms,
    iter_gate_rows,
    iter_room_rows,
    iter_seat_rows,
    iter_visit_rows,
)
from app.services.space.insights import (
    SpaceInsightDraft,
    _gate_by_department,
    _gate_by_gate,
    _gate_by_hour,
    _room_usage,
    _seat_by_area,
    _seat_by_floor,
    _seat_by_slot,
    _seat_status_mix,
    _visit_stats,
    analyze_space_usage,
    build_analysis_facts,
    build_space_insights,
    load_persisted_insights,
    overview_counts,
)


__all__ = [
    "AREA_IMBALANCE_RATIO",
    "AREA_NEGLIGIBLE_SHARE",
    "BATCH_SIZE",
    "HEAVY_READER_VISITS",
    "MAX_INSIGHTS",
    "PEAK_HOUR_RATIO",
    "QUIET_HOUR_RATIO",
    "RELEASE_RATE_ALERT",
    "ROOM_UNDERUSED_SHARE",
    "TIMEOUT_RATE_ALERT",
    "GateAccess",
    "SpaceInsightDraft",
    "_cell",
    "_clean",
    "_exam_stats",
    "_gate_by_department",
    "_gate_by_gate",
    "_gate_by_hour",
    "_replace_dataset",
    "_room_usage",
    "_seat_by_area",
    "_seat_by_floor",
    "_seat_by_slot",
    "_seat_status_mix",
    "_visit_stats",
    "_xlsx_rows",
    "analyze_space_usage",
    "build_analysis_facts",
    "build_space_insights",
    "import_exam_prep",
    "import_gate_accesses",
    "import_gate_visit_counts",
    "import_seat_reservations",
    "import_study_rooms",
    "iter_exam_rows",
    "iter_gate_rows",
    "iter_room_rows",
    "iter_seat_rows",
    "iter_visit_rows",
    "load_exam_term_codes",
    "load_persisted_insights",
    "overview_counts",
    "parse_date",
    "parse_datetime",
    "parse_member_count",
]

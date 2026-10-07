"""图书馆开放数据（`lib-data/`）的目录布局。

**这张表是数据集路径的唯一来源。** 导入脚本与业务服务都必须从这里取路径，
不要在别处拼文件名 —— 曾经 `import_lib_data.py` 与 `lib_book_service.py`
各硬编码一份，目录一改名就有一半的代码读不到数据，而且不报错。

布局约定（全部 ASCII）：

    lib-data/
    ├── scholars/scholars.xlsx              # 学者库（唯一完全真实的数据集）
    ├── catalog/books.csv                   # 馆藏目录 45 万册
    ├── borrowings/borrowings.xlsx          # 借阅快照 → 需求侧洞察
    ├── readers/readers.csv                 # 读者基础表（**未被任何代码导入**）
    ├── space/seat_reservations.csv         # 座位预约
    ├── space/study_room_reservations.xlsx  # 研讨室预约
    ├── space/gate_accesses.xlsx            # 门禁刷卡
    ├── space/gate_visits.xlsx              # 入馆人次
    ├── space/exam_prep.xlsx                # 备考联盟登记
    └── docs/open-data-spec.docx            # 大赛提供的数据说明

`lib-data/` 已在 `.gitignore` 中（约 107 MB，且含读者行为记录），所以目录改名
不能靠提交完成 —— 旧布局用 `scripts/migrate_lib_data_layout.py` 迁移。

`readers/readers.csv` 保留原始文件但**不参与导入**：文档里引用的
「56,817 行 / 5,183 个唯一 ID / 78.1% 跨院系」是**源数据统计**，不是库里的表。
"""

from __future__ import annotations

from pathlib import Path


#: `backend/` —— 本文件在 `backend/app/` 下
BACKEND = Path(__file__).resolve().parent.parent
#: 仓库根目录
ROOT = BACKEND.parent
#: 开放数据默认根目录，可用 `import_lib_data.py --lib-data` 覆盖
DEFAULT_LIB_DATA_DIR = ROOT / "lib-data"

#: 逻辑名 -> 相对 `lib-data/` 的路径。**不要在别处重复这些字符串。**
DATASETS: dict[str, str] = {
    "scholars": "scholars/scholars.xlsx",
    "catalog": "catalog/books.csv",
    "borrowings": "borrowings/borrowings.xlsx",
    "readers": "readers/readers.csv",
    "seat_reservations": "space/seat_reservations.csv",
    "study_rooms": "space/study_room_reservations.xlsx",
    "gate_accesses": "space/gate_accesses.xlsx",
    "gate_visits": "space/gate_visits.xlsx",
    "exam_prep": "space/exam_prep.xlsx",
    "spec": "docs/open-data-spec.docx",
}

#: 空间类数据集。这五份统一按「整表替换」导入，见 `space_service._replace_dataset`。
SPACE_DATASET_NAMES: tuple[str, ...] = (
    "seat_reservations",
    "study_rooms",
    "gate_accesses",
    "gate_visits",
    "exam_prep",
)

#: 迁移前的旧布局 -> 新布局。只被 `scripts/migrate_lib_data_layout.py` 使用。
LEGACY_DATASETS: dict[str, str] = {
    "学者库数据/学者库数据.xlsx": "scholars/scholars.xlsx",
    "借阅数据/图书数据.csv": "catalog/books.csv",
    "图书借阅数据.xlsx": "borrowings/borrowings.xlsx",
    "读者数据/读者数据.csv": "readers/readers.csv",
    "座位系统数据/座位预约.csv": "space/seat_reservations.csv",
    "研讨室数据/研讨室预约.xlsx": "space/study_room_reservations.xlsx",
    "门禁刷卡数据/门禁刷卡.xlsx": "space/gate_accesses.xlsx",
    "门禁入馆数据/门禁入馆人次.xlsx": "space/gate_visits.xlsx",
    "备考联盟数据/备考联盟.xlsx": "space/exam_prep.xlsx",
    "附件2：图书馆开放数据文档说明.docx": "docs/open-data-spec.docx",
}


def lib_data_path(name: str, base: Path | str | None = None) -> Path:
    """取某个数据集在 `lib-data/` 下的绝对路径。

    `base` 用 `import_lib_data.py --lib-data` 覆盖根目录，默认取
    :data:`DEFAULT_LIB_DATA_DIR`。名字不存在时抛 `KeyError`（静默回退成
    一个猜出来的路径会让「数据集缺失」表现成「解析出 0 条」）。
    """
    try:
        relative = DATASETS[name]
    except KeyError:
        raise KeyError(f"unknown lib-data dataset {name!r}; known: {sorted(DATASETS)}") from None
    root = Path(base) if base is not None else DEFAULT_LIB_DATA_DIR
    return root / relative


def missing_datasets(base: Path | str | None = None, names: tuple[str, ...] | None = None) -> list[Path]:
    """返回缺失的数据集路径，供导入脚本在动手前一次性报全，而不是解析到一半才炸。"""
    wanted = names if names is not None else tuple(DATASETS)
    return [path for path in (lib_data_path(n, base) for n in wanted) if not path.exists()]


def legacy_leftovers(base: Path | str | None = None) -> list[Path]:
    """旧布局里仍然存在的文件 —— 用于在导入前提示用户先跑迁移脚本。"""
    root = Path(base) if base is not None else DEFAULT_LIB_DATA_DIR
    return [root / old for old in LEGACY_DATASETS if (root / old).exists()]


__all__ = [
    "BACKEND",
    "DATASETS",
    "DEFAULT_LIB_DATA_DIR",
    "LEGACY_DATASETS",
    "ROOT",
    "SPACE_DATASET_NAMES",
    "legacy_leftovers",
    "lib_data_path",
    "missing_datasets",
]

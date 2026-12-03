"""图书馆开放数据（`LibData/`）的目录布局，`DATASETS` 是数据集路径的唯一来源。"""

from __future__ import annotations

from pathlib import Path

# `backend/` 目录：本文件在 `backend/app/` 下
BACKEND = Path(__file__).resolve().parent.parent
# 仓库根目录
ROOT = BACKEND.parent
# 开放数据默认根目录，可用 `import_lib_data.py --LibData` 覆盖
DEFAULT_LIB_DATA_DIR = ROOT / "LibData"

# 逻辑名 -> 相对 `LibData/` 的路径。不要在别处重复这些字符串。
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

# 空间类数据集。这五份统一按「整表替换」导入，见 `space_service._replace_dataset`。
SPACE_DATASET_NAMES: tuple[str, ...] = (
    "seat_reservations",
    "study_rooms",
    "gate_accesses",
    "gate_visits",
    "exam_prep",
)

# 迁移前的旧布局 -> 新布局。只被 `scripts/migrate_lib_data_layout.py` 使用。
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
    """取某个数据集在 `LibData/` 下的绝对路径。

    Args:
        name: 数据集逻辑名，取自 `DATASETS`。
        base: 根目录覆盖，None 时用 `DEFAULT_LIB_DATA_DIR`。

    Raises:
        KeyError: 名字不在 `DATASETS` 中。
    """
    try:
        relative = DATASETS[name]
    except KeyError:
        raise KeyError(
            f"unknown LibData dataset {name!r}; known: {sorted(DATASETS)}"
        ) from None
    root = Path(base) if base is not None else DEFAULT_LIB_DATA_DIR
    return root / relative


def missing_datasets(
    base: Path | str | None = None, names: tuple[str, ...] | None = None
) -> list[Path]:
    """返回缺失的数据集路径，供导入脚本在动手前一次性报全。

    Args:
        base: 根目录覆盖，None 时用 `DEFAULT_LIB_DATA_DIR`。
        names: 要检查的数据集逻辑名，None 表示全部。
    """
    wanted = names if names is not None else tuple(DATASETS)
    return [
        path for path in (lib_data_path(n, base) for n in wanted) if not path.exists()
    ]


def legacy_leftovers(base: Path | str | None = None) -> list[Path]:
    """返回旧布局里仍然存在的文件，用于在导入前提示先跑迁移脚本。

    Args:
        base: 根目录覆盖，None 时用 `DEFAULT_LIB_DATA_DIR`。
    """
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

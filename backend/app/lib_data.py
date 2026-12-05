"""开放数据目录（LibData）路径映射定义"""

from __future__ import annotations

from pathlib import Path


# 后端根目录与仓库根目录
BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
# 开放数据默认根目录
DEFAULT_LIB_DATA_DIR = ROOT / "LibData"

# 数据集逻辑名到相对路径的映射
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

# 空间分析相关数据集名称元组
SPACE_DATASET_NAMES: tuple[str, ...] = (
    "seat_reservations",
    "study_rooms",
    "gate_accesses",
    "gate_visits",
    "exam_prep",
)

# 旧目录布局到标准布局的迁移映射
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
    """获取数据集绝对路径

    Args:
        name: 数据集逻辑名
        base: 根目录覆盖路径

    Raises:
        KeyError: 数据集逻辑名未注册

    Returns:
        处理结果
    """
    try:
        relative = DATASETS[name]
    except KeyError:
        raise KeyError(f"unknown LibData dataset {name!r}; known: {sorted(DATASETS)}") from None
    root = Path(base) if base is not None else DEFAULT_LIB_DATA_DIR
    return root / relative


def missing_datasets(base: Path | str | None = None, names: tuple[str, ...] | None = None) -> list[Path]:
    """检查并返回缺失的数据集文件路径列表

    Args:
        base: 根目录覆盖路径
        names: 待检查的数据集逻辑名集合

    Returns:
        处理结果
    """
    wanted = names if names is not None else tuple(DATASETS)
    return [path for path in (lib_data_path(n, base) for n in wanted) if not path.exists()]


def legacy_leftovers(base: Path | str | None = None) -> list[Path]:
    """扫描旧目录布局中尚未迁移的残留文件

    Args:
        base: 根目录覆盖路径

    Returns:
        处理结果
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

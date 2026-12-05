"""将本地 LibData 数据集从中文目录布局迁移为 ASCII 布局"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import lib_data  # noqa: E402
from app.cli import support as L  # noqa: E402,N812


CLI_EPILOG = """适用范围：
- LibData/ 已由 .gitignore 排除，目录迁移只能在本地执行
- 旧布局中 `图书借阅数据.xlsx` 位于根目录，门禁数据目录名无法区分；迁移后路径与 app/lib_data.py 的 DATASETS 对应

安全约束：
- 默认只报告计划；显式传入 --apply 才移动文件
- 目标已存在时跳过并报告，不覆盖原始数据
- 已迁移项直接跳过，重复运行无副作用
- 完整目录迁移后，若旧目录为空则删除空目录

用法：
  .venv/Scripts/python.exe scripts/migrate_lib_data_layout.py            # 只报告
  .venv/Scripts/python.exe scripts/migrate_lib_data_layout.py --apply    # 执行迁移
"""


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器

    Returns:
        处理结果
    """
    parser = argparse.ArgumentParser(
        description="Migrate LibData/ to the ASCII layout.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=CLI_EPILOG,
    )
    parser.add_argument(
        "--LibData",
        type=Path,
        default=lib_data.DEFAULT_LIB_DATA_DIR,
        help=f"open-data directory (default: {lib_data.DEFAULT_LIB_DATA_DIR})",
    )
    parser.add_argument("--apply", action="store_true", help="actually move the files")
    return parser


def migrate(root: Path, *, apply: bool) -> int:
    """返回退出码。`apply=False` 时只报告计划

    Args:
        root: 根目录参数
        apply: 布尔结果

    Returns:
        整数结果
    """
    if not root.exists():
        L.fail(f"找不到目录：{root}")
        return 2

    moved = 0
    skipped = 0
    blocked = 0
    empty_dirs: set[Path] = set()

    rows: list[list[str]] = []
    for old_rel, new_rel in lib_data.LEGACY_DATASETS.items():
        old = root / old_rel
        new = root / new_rel
        if not old.exists():
            # 无需迁移的数据状态
            state = "已迁移/不存在" if new.exists() else "缺失"
            skipped += 1
            rows.append([old_rel, new_rel, state])
            continue
        if new.exists():
            # 两份数据同时存在时不覆盖
            blocked += 1
            rows.append([old_rel, new_rel, "目标已存在，跳过"])
            continue
        rows.append([old_rel, new_rel, "将迁移" if not apply else "已迁移"])
        if apply:
            new.parent.mkdir(parents=True, exist_ok=True)
            old.replace(new)
            empty_dirs.add(old.parent)
        moved += 1

    L.title("LibData 布局迁移" + ("" if apply else "（试运行）"))
    L.table(["旧路径", "新路径", "状态"], rows)

    if apply:
        for directory in sorted(empty_dirs, key=lambda p: len(p.parts), reverse=True):
            if directory == root:
                continue
            try:
                next(directory.iterdir())
            except StopIteration:
                directory.rmdir()
                L.info(f"已删除空目录：{directory.relative_to(root)}")
            except OSError as exc:
                L.warn(f"无法处理 {directory}: {exc}")

    print()
    L.info(f"迁移 {moved} 项，跳过 {skipped} 项，受阻 {blocked} 项")
    if not apply and moved:
        L.info("要真正执行，重新运行并加 --apply")
    if blocked:
        L.warn("有项目标已存在，未覆盖 —— 请人工确认后处理")
    return 0


def main() -> int:
    """入口：解析参数并执行迁移

    Returns:
        整数结果
    """
    L.setup_console()
    args = build_parser().parse_args()
    return migrate(args.lib_data, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())

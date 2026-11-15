"""把 backend/data 的旧布局迁移到按用途分层的目录。

默认只打印将要发生的移动，加 `--apply` 才执行。幂等：源不存在时跳过，
目标已存在时也跳过，绝不覆盖已有文件。迁移完成后 data/ 根目录只剩各用途子目录。
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND / "data"

#: (旧相对路径, 新相对路径)；SQLite 的 -wal / -shm 必须跟着主库一起走。
MOVES: tuple[tuple[str, str], ...] = (
    ("library.db", "db/library.db"),
    ("library.db-wal", "db/library.db-wal"),
    ("library.db-shm", "db/library.db-shm"),
    ("checkpoints.db", "checkpoints/checkpoints.db"),
    ("background_tasks.json", "runtime/background_tasks.json"),
    (".secret_key", "runtime/.secret_key"),
    ("demo_seed.json", "seed/demo_seed.json"),
    ("demo_sources.json", "seed/demo_sources.json"),
    (".ast_baseline.json", "baselines/.ast_baseline.json"),
    (".comment_baseline.json", "baselines/.comment_baseline.json"),
    (".comment_fingerprints.json", "baselines/.comment_fingerprints.json"),
    (".comment_scan_tests.json", "baselines/.comment_scan_tests.json"),
    (".prompt_ab_baseline.json", "baselines/.prompt_ab_baseline.json"),
    (".prompt_ab_candidate.json", "baselines/.prompt_ab_candidate.json"),
    ("baseline", "reports"),
    (".review_tmp", "scratch/review_tmp"),
    (".wb_analysis", "scratch/wb_analysis"),
)


def _move(src: Path, dst: Path, *, apply: bool) -> str:
    """移动单个文件或目录，返回可打印的状态说明。

    Args:
        src: 旧路径。
        dst: 新路径。
        apply: False 时只报告，不落盘。
    """
    if not src.exists():
        return "skip: 源不存在"
    if dst.exists():
        return "skip: 目标已存在（不覆盖）"
    if not apply:
        return f"plan: {src.relative_to(DATA_DIR)} -> {dst.relative_to(DATA_DIR)}"

    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return f"moved: {src.relative_to(DATA_DIR)} -> {dst.relative_to(DATA_DIR)}"


def main() -> int:
    """按 MOVES 迁移；返回 0 表示全部成功或已就绪。"""
    parser = argparse.ArgumentParser(description="规范化 backend/data 目录布局")
    parser.add_argument("--apply", action="store_true", help="真正执行移动；默认只预览")
    args = parser.parse_args()

    if not DATA_DIR.exists():
        print(f"数据目录不存在：{DATA_DIR}")
        return 1

    changed = 0
    for old, new in MOVES:
        status = _move(DATA_DIR / old, DATA_DIR / new, apply=args.apply)
        if status.startswith(("plan:", "moved:")):
            changed += 1
        print(f"{old:28} {status}")

    if args.apply:
        leftovers = sorted(path.name for path in DATA_DIR.iterdir() if path.is_file())
        if leftovers:
            print("\n警告：data/ 根目录仍有未归类的文件：" + "、".join(leftovers))
        print(f"\n完成，共处理 {changed} 项。")
    else:
        print(f"\n预览完成：将处理 {changed} 项。加 --apply 执行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

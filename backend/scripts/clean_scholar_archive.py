"""清理红树学人档案：按主题规则裁剪论文、归档无关学人，并支持回滚。

默认 dry-run。确认统计后再加 `--apply`；写库前会自动生成一份独立的 SQLite 备份，
路径会打印在报告里。回滚：

    .venv/Scripts/python.exe scripts/clean_scholar_archive.py --rollback data/backups/scholar-cleanup-*.db

规则文件默认是 `resources/scholar_cleanup_rules.json`。改规则后重跑仍以
`content_archive`（首次清理前的原文）为准，所以放宽规则可以从原文恢复。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.cli.support import connect_sqlite  # noqa: E402
from app.database.session import init_database  # noqa: E402
from app.services import scholar_cleanup_service as cleanup  # noqa: E402
from app.utils.datetimes import now_local_iso, now_local_naive  # noqa: E402


DEFAULT_RULES = BACKEND / "resources" / "scholar_cleanup_rules.json"
DEFAULT_BACKUP_DIR = BACKEND / "data" / "backups"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="清理红树学人档案中的无关论文")
    parser.add_argument("--rules", default=str(DEFAULT_RULES), help="规则 JSON 路径")
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只统计）")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 条（试跑用）")
    parser.add_argument("--sample", type=int, default=10, help="打印多少条抽样")
    parser.add_argument(
        "--include-archived",
        action="store_true",
        help="连已归档条目一起重新评估（放宽规则后恢复）",
    )
    parser.add_argument(
        "--min-kept",
        type=int,
        default=None,
        help="覆盖规则文件里的最少保留论文数",
    )
    parser.add_argument("--report", default=None, help="报告输出路径")
    parser.add_argument("--rollback", default=None, help="按备份库恢复，不需要规则文件")
    return parser


def print_summary(summary: dict, *, sample: int) -> None:
    print(f"  scanned items : {summary['scanned']:,}")
    print(f"  keep          : {summary['kept']:,}")
    print(f"  trim          : {summary['trimmed']:,}")
    print(f"  archive       : {summary['archived']:,}")
    print(f"  papers        : {summary['papers_kept']:,} kept / {summary['papers_removed']:,} removed")
    print("  reasons       :")
    for reason, count in summary.get("reasons", {}).items():
        print(f"    {reason:<32} {count:,}")
    if sample:
        print("  samples       :")
        for item in summary.get("samples", [])[:sample]:
            print(f"    [{item['reason']}] {item['line'][:96]}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.rollback:
        try:
            connection = connect_sqlite()
            stats = cleanup.rollback(connection, Path(args.rollback))
        except Exception as exc:
            print(f"[XX] 回滚失败：{exc}")
            return 2
        print(f"[OK] restored items={stats['restored_items']:,} triples={stats['restored_triples']:,}")
        print(f"     backup -> {stats['backup']}")
        print(f"[--] {stats['note']}")
        return 0

    try:
        rules = cleanup.load_rules(Path(args.rules))
    except Exception as exc:
        print(f"[XX] 规则文件无效：{exc}")
        return 2
    if args.min_kept is not None:
        if args.min_kept < 0:
            print("[XX] --min-kept 不能为负数")
            return 2
        rules.min_kept_papers = args.min_kept

    # 清理脚本可能先于应用启动运行。建表/补列是幂等的，先跑一遍，
    # 否则存量库会缺 content_archive / archive_reason 两列。
    asyncio.run(init_database())

    connection = connect_sqlite()
    try:
        plans = cleanup.build_plan(
            connection,
            rules,
            limit=args.limit,
            include_archived=args.include_archived,
        )
    except Exception as exc:
        print(f"[XX] 读取特藏条目失败：{exc}")
        return 2

    summary = cleanup.summarize(plans, rules)
    summary["mode"] = "apply" if args.apply else "dry-run"
    summary["generated_at"] = now_local_iso()
    print(f"[--] 规则：{args.rules}")
    print_summary(summary, sample=args.sample)

    if not args.apply:
        print("[--] dry-run：没有写库。确认统计后加 --apply。")
        if args.report:
            cleanup.write_report(summary, Path(args.report))
            print(f"[OK] report -> {args.report}")
        return 0

    if not plans:
        print("[--] 没有可处理的条目。")
        return 0

    try:
        backup_path, summary = cleanup.apply_plan(
            connection,
            plans,
            rules=rules,
            backup_dir=DEFAULT_BACKUP_DIR,
        )
    except Exception as exc:
        print(f"[XX] 清理失败：{exc}")
        return 2

    summary["mode"] = "apply"
    summary["generated_at"] = now_local_iso()
    stamp = now_local_naive().strftime("%Y%m%d-%H%M%S")
    report_path = (
        Path(args.report) if args.report else DEFAULT_BACKUP_DIR / f"scholar-cleanup-{stamp}-report.json"
    )
    cleanup.write_report(summary, report_path)
    markdown_path = report_path.with_suffix(".md")
    cleanup.write_markdown_report(summary, markdown_path)
    print(f"[OK] applied. backup -> {backup_path}")
    print(f"[OK] report -> {report_path}")
    print(f"[OK] report -> {markdown_path}")
    print("[--] 裁剪过的条目 is_vectorized=0，请在特藏页点「建立向量索引」重建。")
    print(f"[--] 回滚：python scripts/clean_scholar_archive.py --rollback {backup_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

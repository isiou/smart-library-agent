"""图书馆开放数据导入 CLI：学人/馆藏/借阅需求/空间数据集，幂等，支持 dry-run"""

from __future__ import annotations

import argparse
import asyncio
import logging
import pathlib
import sys
import time


BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import lib_data  # noqa: E402


# 数据集路径统一从 `app.lib_data` 读取
DEFAULT_LIB_DATA = lib_data.DEFAULT_LIB_DATA_DIR
SCHOLARS_XLSX = lib_data.DATASETS["scholars"]
CATALOG_CSV = lib_data.DATASETS["catalog"]

# 备考联盟导入预约登记表
SEAT_CSV = lib_data.DATASETS["seat_reservations"]
ROOM_XLSX = lib_data.DATASETS["study_rooms"]
GATE_XLSX = lib_data.DATASETS["gate_accesses"]
VISIT_XLSX = lib_data.DATASETS["gate_visits"]
EXAM_XLSX = lib_data.DATASETS["exam_prep"]

# 空间类数据集整表替换导入
SPACE_FILES = tuple(
    (name.replace("_", " "), lib_data.DATASETS[name]) for name in lib_data.SPACE_DATASET_NAMES
)


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器

    Returns:
        处理结果
    """
    parser = argparse.ArgumentParser(
        description="Import library open data into the AI library system.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dataset",
        choices=("scholars", "books", "borrowings", "space", "all"),
        default="scholars",
        help="which dataset to import",
    )
    parser.add_argument(
        "--LibData",
        type=pathlib.Path,
        default=DEFAULT_LIB_DATA,
        help=f"path to the open-data directory (default: {DEFAULT_LIB_DATA})",
    )
    parser.add_argument(
        "--min-papers",
        type=int,
        default=5,
        help="only create a 学人 item for authors with at least this many papers (default: 5)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="stop after reading this many papers (for smoke tests)",
    )
    parser.add_argument(
        "--max-scholars",
        type=int,
        default=None,
        help="import at most this many scholars, highest paper count first",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="commit every N scholars (default: 200)",
    )
    parser.add_argument("--embed", action="store_true", help="also build vector embeddings (slow)")
    parser.add_argument("--dry-run", action="store_true", help="parse and report only; write nothing")
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="how many example scholars to print (default: 10)",
    )
    parser.add_argument("--verbose", action="store_true", help="enable INFO logging")
    return parser


def report_distribution(scholars, *, top: int) -> None:
    """打印学人论文数分布与头部样例

    Args:
        scholars: 参数值
        top: 整数结果
    """
    print(f"  scholars (>= min-papers): {len(scholars):,}")
    if not scholars:
        return
    counts = sorted((len(s.papers) for s in scholars), reverse=True)
    print(f"  papers per scholar: max={counts[0]}, median={counts[len(counts) // 2]}, min={counts[-1]}")
    total_papers = sum(counts)
    print(f"  papers covered: {total_papers:,}")
    print(f"  top {top} by paper count:")
    for scholar in sorted(scholars, key=lambda s: len(s.papers), reverse=True)[:top]:
        insts = " / ".join(scholar.institutions[:2]) or "(no affiliation parsed)"
        print(f"    {len(scholar.papers):>4} papers  {scholar.display_name[:34]:<34} @ {insts[:58]}")


def _missing(args: argparse.Namespace, names: tuple[str, ...]) -> list[pathlib.Path]:
    """数据集预检，统一走 `lib_data.missing_datasets()`"""
    return lib_data.missing_datasets(args.lib_data, names)


async def run_scholars(args: argparse.Namespace) -> int:
    """导入学人档案，写库前先做解析校验

    Args:
        args: 参数参数

    Returns:
        整数结果
    """
    from app.services import lib_data_service as svc

    missing = _missing(args, ("scholars",))
    if missing:
        print(f"ERROR: dataset not found: {missing[0]}")
        return 2

    path = args.lib_data / SCHOLARS_XLSX

    print(f"[1/4] reading {path.name} ...")
    started = time.time()
    papers = list(svc.iter_scholar_rows(path, limit=args.limit))
    print(f"      parsed {len(papers):,} papers in {time.time() - started:.1f}s")

    if not papers:
        print("ERROR: no papers parsed -- check the sheet layout")
        return 2

    print(f"[2/4] grouping by author (min-papers={args.min_papers}) ...")
    scholars = svc.group_by_scholar(papers, min_papers=args.min_papers)
    report_distribution(scholars, top=args.top)

    if not scholars:
        print("NOTE: no author reached the threshold; lower --min-papers")
        return 0

    # 写库前核对解析结果
    sample = next((s for s in scholars if s.institutions), None)
    print("[3/4] parse sanity check")
    if sample is not None:
        print(f"      sample scholar : {sample.display_name}")
        print(f"      institutions   : {sample.institutions[:3]}")
        print(f"      journals       : {sample.journals[:2]}")
        print(f"      years          : {sample.years[:3]} ... {sample.years[-1:] if sample.years else ''}")
        print(f"      doc_types      : {sample.doc_types[:3]}")
        from collections import Counter

        dt = Counter(p.doc_type for p in papers)
        print(f"      NOTE: '论文分类' is a DOCUMENT TYPE, not a subject. Top: {dt.most_common(3)}")
    else:
        print("      WARNING: no affiliations parsed -- check the affiliation regex")

    if args.dry_run:
        print("[4/4] dry-run: nothing written")
        # 渲染样例以检查产物形状
        if sample is not None:
            from app.services.lib_data_service import (
                build_content,
                build_description,
                build_triples,
            )

            print("\n--- example item ---")
            print(f"title       : {sample.display_name}")
            print(f"description : {build_description(sample)[:200]}")
            print(f"content(head): {build_content(sample)[:200]!r}")
            triples = build_triples(sample)
            print(f"triples     : {len(triples)}")
            for triple in triples[:4]:
                print(f"   {triple['subject'][:26]:<26} --{triple['predicate']}--> {triple['object'][:44]}")
        return 0

    if args.max_scholars:
        scholars = sorted(scholars, key=lambda s: len(s.papers), reverse=True)[: args.max_scholars]
        print(f"      capped to {len(scholars):,} scholars (--max-scholars)")

    from app.database.session import async_session

    print(f"[4/4] importing {len(scholars):,} scholars (batch={args.batch_size}) ...")

    def progress(done: int, total: int) -> None:
        """progress信息

        Args:
            done: 整数结果
            total: 整数结果
        """
        pct = done / total * 100
        # 控制台输出使用 ASCII
        print(f"      {done:>7,}/{total:,}  {pct:5.1f}%")

    stats = await svc.import_scholars(
        async_session,
        scholars,
        batch_size=args.batch_size,
        embed=args.embed,
        progress=progress,
    )

    print("\nresult:")
    for key, value in stats.to_dict().items():
        print(f"  {key}: {value}")
    print(f"  elapsed: {time.time() - started:.1f}s")
    return 0


async def run_books(args: argparse.Namespace) -> int:
    """把真实馆藏目录（45.3 万条）导入 books 表

    Args:
        args: 参数参数

    Returns:
        整数结果
    """
    from app.database.session import async_session
    from app.services import lib_book_service as books_svc

    missing = _missing(args, ("catalog",))
    if missing:
        print(f"ERROR: dataset not found: {missing[0]}")
        return 2

    path = args.lib_data / CATALOG_CSV

    print(f"[1/2] reading {path.name} ({path.stat().st_size / 1024 / 1024:.0f} MB) ...")
    started = time.time()

    # 先汇总类目再分批导入
    from collections import Counter

    classes: Counter = Counter()
    sample_rows = []
    parsed_count = 0
    for row in books_svc.iter_catalog_rows(path, limit=args.limit):
        parsed_count += 1
        classes[row.category] += 1
        if len(sample_rows) < 2:
            sample_rows.append(row)
    print(f"      parsed {parsed_count:,} catalog rows in {time.time() - started:.1f}s")

    # 写库前报告类目映射
    unclassified = classes.pop(None, 0)
    print(f"      classified: {sum(classes.values()):,}   unclassified: {unclassified:,}")
    print(f"      top classes: {classes.most_common(5)}")
    print("      sample:")
    for row in sample_rows:
        print(f"        marc_no={row.marc_no[:14]}… call_no={row.call_no!r} category={row.category!r}")
        print(f"        title={row.title[:60]!r}")

    if args.dry_run:
        print("[2/2] dry-run: nothing written")
        return 0

    print(f"[2/2] importing (batch={args.batch_size}) ...")

    def progress(done: int) -> None:
        """progress信息

        Args:
            done: 整数结果
        """
        if done % (args.batch_size * 20) == 0:
            print(f"      {done:>9,} rows")

    rows = books_svc.iter_catalog_rows(path, limit=args.limit)
    stats = await books_svc.import_catalog(async_session, rows, batch_size=args.batch_size, progress=progress)

    print("\nresult:")
    for key, value in stats.to_dict().items():
        print(f"  {key}: {value}")
    print(f"  elapsed: {time.time() - started:.1f}s")
    return 0


async def run_borrowings(args: argparse.Namespace) -> int:
    """从借阅快照推导需求侧洞察（只做聚合）

    Args:
        args: 参数参数

    Returns:
        整数结果
    """
    from app.database.session import async_session
    from app.services import lib_book_service as books_svc

    started = time.time()
    print("[1/2] computing class-level demand vs holdings ...")
    print("      NOTE: the two datasets share only 0.8% of call numbers, so this is a")
    print("            distribution-level comparison, never a per-book one.")

    result = await books_svc.import_demand_insights(
        async_session,
        lib_data_dir=args.lib_data,
        progress=lambda r: print(f"      {r}"),
    )

    print("[2/2] insights stored")
    print(f"  elapsed: {time.time() - started:.1f}s")
    print(f"  demand rows: {result['demand_rows']:,}   insights: {result['insights']}")
    if result.get("top_gap"):
        print(f"  strongest gap class: {result['top_gap']}")
    print("\n  Open /insights in the UI, or GET /api/v1/insights/collection?refresh=false")
    return 0


async def run_space(args: argparse.Namespace) -> int:
    """导入五份空间数据集并产出分布级洞察

    Args:
        args: 参数参数

    Returns:
        整数结果
    """
    from app.database.session import async_session
    from app.services import space_service as space

    started = time.time()
    missing = _missing(args, lib_data.SPACE_DATASET_NAMES)
    if missing:
        print("ERROR: dataset(s) not found:")
        for path in missing:
            print(f"  {path}")
        return 2

    loaders = {
        SEAT_CSV: (
            "seat_reservations",
            space.import_seat_reservations,
            space.iter_seat_rows,
        ),
        ROOM_XLSX: (
            "study_room_reservations",
            space.import_study_rooms,
            space.iter_room_rows,
        ),
        GATE_XLSX: ("gate_accesses", space.import_gate_accesses, space.iter_gate_rows),
        VISIT_XLSX: (
            "gate_visit_counts",
            space.import_gate_visit_counts,
            space.iter_visit_rows,
        ),
        EXAM_XLSX: (
            "exam_prep_registrations",
            space.import_exam_prep,
            space.iter_exam_rows,
        ),
    }

    # 先解析再写入
    print("[1/2] parse check")
    parsed: dict[str, list] = {}
    for label, rel in SPACE_FILES:
        path = args.lib_data / rel
        table, _import, iterator = loaders[rel]
        rows = list(iterator(path))
        parsed[rel] = rows
        empty = sum(1 for r in rows if not any(v for k, v in r.items() if k != "member_count"))
        print(f"      {label:20} {len(rows):>9,} rows   empty={empty:,}   -> {table}")
        if not rows:
            print(f"ERROR: no rows parsed from {path.name} -- check the layout")
            return 2

    if args.dry_run:
        print("[2/2] dry-run: nothing written")
        seat = parsed[SEAT_CSV][0]
        print(f"      sample seat  : {seat}")
        gate = parsed[GATE_XLSX][0]
        print(f"      sample gate  : {gate}")
        room = parsed[ROOM_XLSX][0]
        print(f"      sample room  : {room}")
        return 0

    print("[2/2] importing (full replace per dataset) ...")
    # 初始化数据库 schema
    from app.database.session import init_database

    await init_database()
    for label, rel in SPACE_FILES:
        _table, importer, _it = loaders[rel]
        n = await importer(async_session, args.lib_data / rel)
        print(f"      {label:20} stored {n:>9,}")

    print("      analysing (SQL aggregation only) ...")
    async with async_session() as session:
        drafts = await space.analyze_space_usage(session, persist=True)
        counts = await space.overview_counts(session)

    print("\nresult:")
    print(
        f"  seats: {counts['seats']:,}  rooms: {counts['rooms']:,}  "
        f"gate: {counts['gate']:,}  readers: {counts['readers']:,}"
    )
    print(f"  insights: {len(drafts)}")
    for draft in drafts:
        # 进度标签使用 ASCII
        print(f"    [{draft.kind}/{draft.severity}] {draft.title[:64]}")
    print(f"  elapsed: {time.time() - started:.1f}s")
    print("\n  Open /space in the UI, or GET /api/v1/space/insights")
    return 0


async def main() -> int:
    """按数据集分发导入任务

    Returns:
        整数结果
    """
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    leftovers = lib_data.legacy_leftovers(args.lib_data)
    if leftovers:
        # 检测到旧布局时提示迁移脚本
        print("ERROR: found the legacy LibData layout (ASCII layout expected):")
        for path in leftovers:
            print(f"  {path}")
        print("  Run first: .venv/Scripts/python.exe scripts/migrate_lib_data_layout.py --apply")
        return 2

    if args.dataset == "scholars":
        return await run_scholars(args)
    if args.dataset == "books":
        return await run_books(args)
    if args.dataset == "borrowings":
        return await run_borrowings(args)
    if args.dataset == "space":
        return await run_space(args)
    if args.dataset == "all":
        # 按依赖顺序导入数据集
        for step in (run_books, run_borrowings, run_space, run_scholars):
            code = await step(args)
            if code != 0:
                return code
        return 0
    print(f"ERROR: dataset {args.dataset!r} is not implemented yet")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

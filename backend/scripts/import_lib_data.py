"""图书馆开放数据导入 CLI。

用法（在 backend/ 下运行）::

    # 先看规模，不写库
    .venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run

    # 正式导入（默认每个学人至少 5 篇论文）
    .venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars

    # 换门槛、并只导入前 N 位学人（先小规模验证）
    .venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --min-papers 20 --limit 50

    # 同时建立向量索引（慢：要调 bge-m3，建议配合 --limit）
    .venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --embed --limit 200

    # 全量：馆藏目录 → 借阅需求 → 空间 → 学者库（顺序有依赖，不要打乱）
    .venv/Scripts/python.exe scripts/import_lib_data.py --dataset all

设计要点：

* **幂等**：以 `libdata:scholar:<规范名>` 为外部键，重跑是更新不是重复插入。
* **分批提交**：默认每 200 位学人提交一次，失败只影响当前批次。
* **控制台输出全用 ASCII**：本机控制台是 GBK，中文进度会变乱码；
  详细日志走 logging，需要中文报告时看日志或数据库。
* **`--dry-run` 不写任何东西**，只报告规模与样例，便于先确认解析是否正确。
"""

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

DEFAULT_LIB_DATA = BACKEND.parent / "lib-data"
SCHOLARS_XLSX = "学者库数据/学者库数据.xlsx"
CATALOG_CSV = "借阅数据/图书数据.csv"

# 空间维度（大赛四大维度之一）。原始文件按数据集类别分目录存放。
SEAT_CSV = "座位系统数据/座位预约.csv"
ROOM_XLSX = "研讨室数据/研讨室预约.xlsx"
GATE_XLSX = "门禁刷卡数据/门禁刷卡.xlsx"
VISIT_XLSX = "门禁入馆数据/门禁入馆人次.xlsx"
# 备考联盟：考研/考公/司法/雅思托福的长期备考座位登记。
# 该文件有两张表，「预约登记」是超集，Sheet1 是它的严格子集（多一列学期代码），
# 所以只导前者 —— 两张都导会重复计数。
EXAM_XLSX = "备考联盟数据/备考联盟.xlsx"

# 空间类数据集统一按「整表替换」导入（见 space_service._replace_dataset）。
# 已知边界：入馆人次表只覆盖 56,817 名读者中的 40,000 人，其余行在源文件里是空的。
SPACE_FILES = (
    ("seat reservations", SEAT_CSV),
    ("study rooms", ROOM_XLSX),
    ("gate access", GATE_XLSX),
    ("gate visit counts", VISIT_XLSX),
    ("exam prep", EXAM_XLSX),
)


def build_parser() -> argparse.ArgumentParser:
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
        "--lib-data",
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
    parser.add_argument("--batch-size", type=int, default=200, help="commit every N scholars (default: 200)")
    parser.add_argument("--embed", action="store_true", help="also build vector embeddings (slow)")
    parser.add_argument("--dry-run", action="store_true", help="parse and report only; write nothing")
    parser.add_argument(
        "--top", type=int, default=10, help="how many example scholars to print (default: 10)"
    )
    parser.add_argument("--verbose", action="store_true", help="enable INFO logging")
    return parser


def report_distribution(scholars, *, top: int) -> None:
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


async def run_scholars(args: argparse.Namespace) -> int:
    from app.services import lib_data_service as svc

    path = args.lib_data / SCHOLARS_XLSX
    if not path.exists():
        print(f"ERROR: dataset not found: {path}")
        return 2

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

    # Sanity-check the two parsing traps on real rows before writing anything.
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
        # Show one fully rendered example so the shape is inspectable.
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
        pct = done / total * 100
        # ASCII-only: the console here is GBK and would mangle a Chinese progress line.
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
    """Import the real catalog (453k records) into the books table."""
    from app.database.session import async_session
    from app.services import lib_book_service as books_svc

    path = args.lib_data / CATALOG_CSV
    if not path.exists():
        print(f"ERROR: dataset not found: {path}")
        return 2

    print(f"[1/2] reading {path.name} ({path.stat().st_size / 1024 / 1024:.0f} MB) ...")
    started = time.time()

    # First pass computes the small category summary without retaining hundreds
    # of thousands of ORM input records in memory. A second pass streams rows to
    # the transactional batch importer below.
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

    # Report the class mapping before writing, since a wrong mapping would be silent.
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
    """Derive demand-side insights from the borrowing snapshot (aggregate only)."""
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
    """Import the four space datasets and produce distribution-level insights.

    Every conclusion here is aggregate (floor / area / hour / department). The reader
    ids in this data are anonymised placeholders, so no per-person conclusion is
    emitted — see the space_service module docstring.
    """
    from app.database.session import async_session
    from app.services import space_service as space

    started = time.time()
    missing = [rel for _, rel in SPACE_FILES if not (args.lib_data / rel).exists()]
    if missing:
        print("ERROR: dataset(s) not found:")
        for rel in missing:
            print(f"  {args.lib_data / rel}")
        return 2

    loaders = {
        SEAT_CSV: ("seat_reservations", space.import_seat_reservations, space.iter_seat_rows),
        ROOM_XLSX: ("study_room_reservations", space.import_study_rooms, space.iter_room_rows),
        GATE_XLSX: ("gate_accesses", space.import_gate_accesses, space.iter_gate_rows),
        VISIT_XLSX: ("gate_visit_counts", space.import_gate_visit_counts, space.iter_visit_rows),
        EXAM_XLSX: ("exam_prep_registrations", space.import_exam_prep, space.iter_exam_rows),
    }

    # Pass 1: parse only, so a broken parser is caught before anything is written.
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
    # The space tables are new; unlike the other datasets this script may be the
    # first thing to run against an existing library.db, so make sure the schema
    # exists. init_database() is create_all + migrations, both idempotent.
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
        # ASCII-only label; the Chinese title may not survive a GBK console.
        print(f"    [{draft.kind}/{draft.severity}] {draft.title[:64]}")
    print(f"  elapsed: {time.time() - started:.1f}s")
    print("\n  Open /space in the UI, or GET /api/v1/space/insights")
    return 0


async def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if args.dataset == "scholars":
        return await run_scholars(args)
    if args.dataset == "books":
        return await run_books(args)
    if args.dataset == "borrowings":
        return await run_borrowings(args)
    if args.dataset == "space":
        return await run_space(args)
    if args.dataset == "all":
        # Order matters:
        # 1. 馆藏目录 must come first — the demand analysis counts holdings by class,
        #    so running it before the catalog would compare borrowings against nothing.
        # 2. scholars was previously **missing here**: `--dataset all` skipped the
        #    scholar library entirely, so anyone expecting a full import got an empty
        #    特藏. Keep it last because it is the slowest (~3 min).
        for step in (run_books, run_borrowings, run_space, run_scholars):
            code = await step(args)
            if code != 0:
                return code
        return 0
    print(f"ERROR: dataset {args.dataset!r} is not implemented yet")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

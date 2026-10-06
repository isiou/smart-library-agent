"""图书馆开放数据：馆藏目录与借阅需求导入。

`图书数据.csv`（453,233 册）→ `Book` 表。`图书借阅数据.xlsx`（36,908 条）→ 需求侧洞察。

## 为什么借阅数据不写成 BorrowingRecord

借阅数据**没有日期列**，且读者标识是匿名化占位值（详见 AGENTS.md）。写成
`BorrowingRecord` 会同时伪造两件事：借阅时间与借阅人。所以这里只提取**聚合需求信号**：

* 分类级需求（按索书号首字母） vs 馆藏供给 → `CollectionInsight(kind="category_gap")`
* 高频借阅题名 → `CollectionInsight(kind="borrowed_hot")`

## 行级 join 不成立，分类级成立

实测：借阅索书号与馆藏索书号的交集只有 **192 / 23,068（0.8%）** —— 两份数据来自
不同时期的快照。因此**不能**声称「某本书需求高」；能成立的是「某个中图法大类
需求高于馆藏占比」。这个区分必须保留，否则结论就是编的。

两者共用中图法分类体系，所以分布级比较是有效的。
"""

from __future__ import annotations

import csv
import logging
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select

from app.database.models import Book, CollectionInsight


logger = logging.getLogger(__name__)

# 中图法一级类（22 类）
CLCN_CLASSES: dict[str, str] = {
    "A": "马列主义",
    "B": "哲学宗教",
    "C": "社会科学总论",
    "D": "政治法律",
    "E": "军事",
    "F": "经济",
    "G": "文化教育",
    "H": "语言文字",
    "I": "文学",
    "J": "艺术",
    "K": "历史地理",
    "N": "自然科学总论",
    "O": "数理科学",
    "P": "天文学地球",
    "Q": "生物科学",
    "R": "医药卫生",
    "S": "农业科学",
    "T": "工业技术",
    "U": "交通运输",
    "V": "航空航天",
    "X": "环境安全",
    "Z": "综合性图书",
}

# 用于洞察的阈值
MIN_DEMAND_ROWS = 30  # 分类内借阅样本太少则不做结论
MIN_HOLDINGS = 100  # 馆藏太少则倍率不稳定
GAP_RATIO = 1.3  # 借阅占比 / 馆藏占比 达到此值视为缺口
HOT_TITLES = 15  # 高频借阅榜条数

_CALLNO_CLASS_RE = re.compile(r"^\s*([A-Za-z])")


def classify_callno(call_no: str) -> str | None:
    """Map a call number to a 中图法 class label, e.g. ``I247.5/628`` -> ``I 文学``.

    Returns ``None`` when the call number is empty or does not start with a letter
    (some records use numeric or other schemes) — those are excluded from the
    category analysis rather than bucketed into a misleading "其他".
    """
    match = _CALLNO_CLASS_RE.match(call_no or "")
    if not match:
        return None
    letter = match.group(1).upper()
    name = CLCN_CLASSES.get(letter)
    return f"{letter} {name}" if name else None


@dataclass
class CatalogRow:
    marc_no: str
    title: str
    author: str
    publisher: str
    call_no: str
    category: str | None
    language: str
    doc_type: str


def iter_catalog_rows(path, *, limit: int | None = None) -> Iterator[CatalogRow]:
    """Stream the catalog CSV. 80 MB, so it is read incrementally, never loaded whole."""
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        yielded = 0
        for row in reader:
            title = (row.get("TITLE") or "").strip()
            marc_no = (row.get("ID") or "").strip()
            if not marc_no:
                continue
            if not title:
                # title is NOT NULL; one row in the source has no title.
                title = "(无题名)"

            call_no = (row.get("CALLNO") or "").strip()
            yield CatalogRow(
                marc_no=marc_no[:64],
                title=title[:200],
                author=(row.get("AUTHOR") or "").strip()[:100],
                publisher=(row.get("PUBLISHER") or "").strip()[:100],
                call_no=call_no[:64],
                category=classify_callno(call_no),
                language=(row.get("LANGUAGE") or "").strip()[:40],
                doc_type=(row.get("DOCTYPE") or "").strip()[:40],
            )
            yielded += 1
            if limit is not None and yielded >= limit:
                return


@dataclass
class BookImportStats:
    rows: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "rows": self.rows,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "error_count": len(self.errors),
            "errors": self.errors[:5],
        }


async def import_catalog(
    session_factory,
    rows: Iterator[CatalogRow] | list[CatalogRow],
    *,
    batch_size: int = 1000,
    progress=None,
) -> BookImportStats:
    """Upsert catalog rows into ``books``, keyed by ``marc_no``.

    One session per batch, same as the scholars import: bounded transactions avoid
    the SQLite temp-storage failure and keep the identity map small.

    Existing books without a ``marc_no`` (the seeded demo rows) are left untouched.
    """
    stats = BookImportStats()
    buffer: list[CatalogRow] = []
    done = 0

    async def flush(batch: list[CatalogRow]) -> None:
        nonlocal done
        if not batch:
            return
        async with session_factory() as session:
            keys = [row.marc_no for row in batch]
            existing = {
                b.marc_no: b
                for b in (await session.execute(select(Book).where(Book.marc_no.in_(keys)))).scalars().all()
            }
            for row in batch:
                book = existing.get(row.marc_no)
                if book is None:
                    session.add(
                        Book(
                            marc_no=row.marc_no,
                            title=row.title,
                            author=row.author or None,
                            publisher=row.publisher or None,
                            call_no=row.call_no or None,
                            category=row.category,
                            # 语种与文献类型没有独立列，放进 description 以便检索时可见
                            description=f"{row.doc_type}｜{row.language}" if row.doc_type else None,
                            status="available",
                        )
                    )
                    stats.created += 1
                else:
                    book.title = row.title
                    book.author = row.author or None
                    book.publisher = row.publisher or None
                    book.call_no = row.call_no or None
                    book.category = row.category
                    stats.updated += 1
            await session.commit()
        done += len(batch)
        if progress is not None:
            progress(done)

    for row in rows:
        stats.rows += 1
        buffer.append(row)
        if len(buffer) >= batch_size:
            await flush(buffer)
            buffer = []
    await flush(buffer)
    return stats


# ============================================================
# 借阅需求 → 洞察（聚合级，不是行级）
# ============================================================


@dataclass
class DemandRow:
    call_no: str
    title: str


def iter_demand_rows(path) -> Iterator[DemandRow]:
    """Stream 借阅记录 for the demand signal (no dates available)."""
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[workbook.sheetnames[0]]
        for i, row in enumerate(sheet.iter_rows(values_only=True)):
            if i == 0:
                continue
            call_no = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
            title = str(row[3]).strip() if len(row) > 3 and row[3] is not None else ""
            if call_no or title:
                yield DemandRow(call_no=call_no, title=title)
    finally:
        workbook.close()


def build_demand_insights(
    holdings_by_class: Counter,
    demand_by_class: Counter,
    hot_titles: list[tuple[str, int]],
) -> list[dict]:
    """Turn class-level supply/demand counters into insight payloads.

    Pure function so the thresholds and arithmetic are unit-testable.
    """
    insights: list[dict] = []

    total_holdings = sum(holdings_by_class.values())
    total_demand = sum(demand_by_class.values())

    if total_holdings and total_demand:
        gaps = []
        for label, demand in demand_by_class.items():
            holdings = holdings_by_class.get(label, 0)
            if demand < MIN_DEMAND_ROWS or holdings < MIN_HOLDINGS:
                continue
            demand_share = demand / total_demand
            holding_share = holdings / total_holdings
            if holding_share <= 0:
                continue
            ratio = demand_share / holding_share
            if ratio >= GAP_RATIO:
                gaps.append((ratio, label, demand, holdings, demand_share, holding_share))

        for ratio, label, demand, holdings, demand_share, holding_share in sorted(gaps, reverse=True):
            insights.append(
                {
                    "kind": "category_gap",
                    "severity": "high" if ratio >= 1.5 else "medium",
                    "title": f"分类「{label}」需求高于馆藏占比（{ratio:.2f}×）",
                    "detail": (
                        f"借阅数据中该分类占 {demand_share:.1%}（{demand:,} 次），"
                        f"但馆藏只占 {holding_share:.1%}（{holdings:,} 册），倍率 {ratio:.2f}×。"
                        "建议优先补充该分类新书。"
                    ),
                    "evidence": {
                        "class": label,
                        "demand_rows": demand,
                        "holdings": holdings,
                        "demand_share": round(demand_share, 4),
                        "holding_share": round(holding_share, 4),
                        "ratio": round(ratio, 3),
                        "source": "图书馆开放数据·借阅数据 × 图书数据",
                        "caveat": "分类级比较（两数据集索书号交集仅 0.8%，无法做行级 join）",
                    },
                }
            )

    if hot_titles:
        insights.append(
            {
                "kind": "borrowed_hot",
                "severity": "info",
                "title": f"借阅热度 TOP{TITLES_SHOWN} 题名",
                "detail": "按借阅记录条数排序的高需求题名，可作为阅读推广与采购参考。",
                "evidence": {
                    "titles": [{"title": t, "borrows": c} for t, c in hot_titles],
                    "caveat": "借阅数据无日期字段，且读者标识为匿名占位值，因此这是累计快照而非趋势",
                },
            }
        )

    return insights


TITLES_SHOWN = 20


async def import_demand_insights(
    session_factory,
    *,
    lib_data_dir,
    progress=None,
) -> dict:
    """Compute and store demand-side insights from the borrowing snapshot."""
    demand_by_class: Counter = Counter()
    titles: Counter = Counter()

    for row in iter_demand_rows(lib_data_dir / "图书借阅数据.xlsx"):
        label = classify_callno(row.call_no)
        if label:
            demand_by_class[label] += 1
        if row.title:
            titles[row.title] += 1

    # Holdings come from the imported catalog.
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(Book.category, func.count(Book.id))
                .where(Book.category.is_not(None), Book.category != "")
                .group_by(Book.category)
            )
        ).all()
    holdings_by_class: Counter = Counter({category: count for category, count in rows})

    insights = build_demand_insights(
        holdings_by_class,
        demand_by_class,
        titles.most_common(TITLES_SHOWN),
    )

    async with session_factory() as session:
        # Replace only the kinds this import owns, so insights produced by the
        # on-demand analyser (idle / duplicate) are not wiped.
        await session.execute(
            delete(CollectionInsight).where(CollectionInsight.kind.in_(["category_gap", "borrowed_hot"]))
        )
        for payload in insights:
            session.add(CollectionInsight(**payload))
        await session.commit()

    result = {
        "demand_rows": sum(demand_by_class.values()),
        "demand_classes": len(demand_by_class),
        "holding_classes": len(holdings_by_class),
        "insights": len(insights),
        "top_gap": insights[0]["evidence"]["class"]
        if insights and insights[0]["kind"] == "category_gap"
        else None,
    }
    if progress is not None:
        progress(result)
    return result

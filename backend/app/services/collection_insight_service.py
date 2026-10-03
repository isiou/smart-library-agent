"""馆藏管理智能体（Tier 2.7）。

赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点、破损检测」。

「破损检测」需要 RFID/图像硬件，本项目是纯软件系统，因此这里把「盘点」重新定义为
**数据侧盘点**——用借阅与馆藏数据发现真实的馆藏问题。下面每一项都是图书馆实际会用来
做采购与剔旧决策的指标，而且全部基于库里已有的数据。

四类洞察：
  * ``purchase``     高需求低供给：借阅次数高但复本少 → 建议采购
  * ``idle``         长期零借阅 → 复本冗余或需要阅读推广介入
  * ``duplicate``    同书名多记录 → 编目重复
  * ``category_gap`` 分类覆盖与借阅需求不匹配 → 结构性采购缺口

## 为什么全部改成 SQL 聚合（重要）

原实现把整张 ``books`` 表读进 Python（``select(Book)``）再做分析。该写法是在
``books`` 只有 22 行时写的，本身没问题。但导入开放数据的 **453,233 册**馆藏之后：

  * 实例化 45 万个 ORM 对象 → 进程内存涨到 **约 3 GB**
  * 整个分析期间 session 的事务一直打开
  * 数据库被锁住，连 ``SELECT count(*)`` 和登录时的用户查询都返回
    ``sqlite3.OperationalError: database is locked``，最后 503/500 连锁失败

而且 ``analyze()`` 里有一段 ``next((b for b in books if b.id == record.book_id), None)``，
是 **O(借阅记录数 × 馆藏数)** 的 Python 线性扫描 —— 当前只有 7 条借阅记录所以没暴露，
一旦借阅表增长（开放数据里有 36,908 行）就会变成分钟级。

现在每个查询的结果集都是**常数级**（分类数 ≤ 30、候选书 ≤ 20），只做聚合与 JOIN，
不把整表搬进内存。阈值与判定逻辑保持不变，仍然集中在模块常量里以便复核。
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database.models import Book, BorrowingRecord, CollectionInsight


logger = logging.getLogger(__name__)

# Thresholds — kept as module constants so a library can tune them without touching logic.
IDLE_DAYS = 365  # 超过一年没被借过视为闲置
ACTIVE_DAYS = 180  # 统计窗口
HIGH_DEMAND_BORROWS = 2  # 窗口内借阅次数达到此值视为高需求
LOW_COPIES = 1  # 复本数低于此值视为供给不足
CATEGORY_GAP_RATIO = 2.0  # 借阅占比 / 馆藏占比 超过此值视为结构性缺口
# Kept small on purpose: the insight list is for humans, and a bounded result set is
# what keeps this endpoint from loading the catalogue into memory.
MAX_PURCHASE_INSIGHTS = 10
MAX_GAP_INSIGHTS = 5
SAMPLE_SIZE = 8

# The kinds this analyser owns (and therefore replaces on recompute).
# `category_gap` / `borrowed_hot` belong to the open-data import — see build_insights.
OWNED_KINDS = ("purchase", "idle", "duplicate")


@dataclass
class Insight:
    kind: str
    title: str
    detail: str
    severity: str = "info"
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "detail": self.detail,
            "severity": self.severity,
            "evidence": self.evidence,
        }


# ============================================================
# SQL 聚合（结果集恒定大小，不随馆藏规模增长）
# ============================================================


async def _holdings_by_category(session: AsyncSession) -> Counter:
    """馆藏按分类计数。≤ 中图法类数（约 30 行）。"""
    rows = (
        await session.execute(
            select(Book.category, func.count(Book.id))
            .where(Book.category.is_not(None))
            .group_by(Book.category)
        )
    ).all()
    return Counter(dict(rows))


async def _demand_by_category(session: AsyncSession) -> Counter:
    """借阅需求按分类计数（JOIN，不取回明细）。"""
    rows = (
        await session.execute(
            select(Book.category, func.count(BorrowingRecord.id))
            .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
            .where(Book.category.is_not(None))
            .group_by(Book.category)
        )
    ).all()
    return Counter(dict(rows))


async def _idle_counts(session: AsyncSession, cutoff: datetime) -> tuple[int, int]:
    """(从未借阅数, 最近一次借阅早于 cutoff 的数量)。两个标量查询。"""
    never = (
        await session.execute(
            select(func.count(Book.id)).where(
                ~select(BorrowingRecord.id).where(BorrowingRecord.book_id == Book.id).exists()
            )
        )
    ).scalar() or 0

    stale = (
        await session.execute(
            select(func.count(Book.id)).where(
                select(BorrowingRecord.id).where(BorrowingRecord.book_id == Book.id).exists(),
                ~select(BorrowingRecord.id)
                .where(
                    BorrowingRecord.book_id == Book.id,
                    BorrowingRecord.borrowed_at >= cutoff,
                )
                .exists(),
            )
        )
    ).scalar() or 0

    return never, stale


async def _duplicate_titles(session: AsyncSession) -> tuple[int, list[dict]]:
    """(同书名分组数, 样例)。计数用子查询聚合，样例单独 LIMIT。"""
    grouped = (
        select(Book.title)
        .where(Book.title.is_not(None), Book.title != "")
        .group_by(Book.title)
        .having(func.count(Book.id) > 1)
        .subquery()
    )
    total = (await session.execute(select(func.count()).select_from(grouped))).scalar() or 0

    sample_rows = (
        await session.execute(
            select(Book.title, func.count(Book.id).label("copies"))
            .where(Book.title.is_not(None), Book.title != "")
            .group_by(Book.title)
            .having(func.count(Book.id) > 1)
            .order_by(func.count(Book.id).desc())
            .limit(SAMPLE_SIZE)
        )
    ).all()

    return total, [{"title": title, "copies": copies} for title, copies in sample_rows]


async def _hot_low_supply(session: AsyncSession, window_start: datetime) -> list[dict]:
    """高需求低供给候选：先按借阅聚合取前 N 本，再补元数据与复本数。

    只有 ≤ MAX_PURCHASE_INSIGHTS 本书会进入第二步，因此是常数级开销。
    """
    hot_rows = (
        await session.execute(
            select(BorrowingRecord.book_id, func.count(BorrowingRecord.id).label("n"))
            .where(BorrowingRecord.borrowed_at.is_not(None), BorrowingRecord.borrowed_at >= window_start)
            .group_by(BorrowingRecord.book_id)
            .having(func.count(BorrowingRecord.id) >= HIGH_DEMAND_BORROWS)
            .order_by(func.count(BorrowingRecord.id).desc())
            .limit(MAX_PURCHASE_INSIGHTS * 3)
        )
    ).all()
    if not hot_rows:
        return []

    counts = dict(hot_rows)
    other = aliased(Book)
    rows = (
        await session.execute(
            select(
                Book.id,
                Book.title,
                Book.author,
                Book.category,
                select(func.count(other.id))
                .where(other.title == Book.title)
                .scalar_subquery()
                .label("copies"),
            ).where(Book.id.in_(list(counts)))
        )
    ).all()

    out: list[dict] = []
    for book_id, title, author, category, copies in rows:
        if (copies or 0) <= LOW_COPIES:
            out.append(
                {
                    "book_id": book_id,
                    "title": title,
                    "author": author,
                    "category": category,
                    "recent_borrows": counts.get(book_id, 0),
                    "copies": copies or 0,
                }
            )
    out.sort(key=lambda item: item["recent_borrows"], reverse=True)
    return out[:MAX_PURCHASE_INSIGHTS]


# ============================================================
# 纯函数：把聚合结果转成洞察（可单测，无 IO）
# ============================================================


def build_insights(
    *,
    holdings: Counter,
    demand: Counter,
    hot_low_supply: list[dict],
    idle_never: int,
    idle_stale: int,
    idle_sample: list[dict],
    duplicate_groups: int,
    duplicate_sample: list[dict],
) -> list[Insight]:
    """Turn aggregate counters into insight payloads. No database access."""
    insights: list[Insight] = []

    for item in hot_low_supply:
        insights.append(
            Insight(
                kind="purchase",
                severity="high",
                title=f"建议采购：《{item['title']}》",
                detail=(
                    f"近 {ACTIVE_DAYS} 天借阅 {item['recent_borrows']} 次，"
                    f"但馆内仅 {item['copies']} 册（无复本）。"
                    "建议增加复本，或采购同主题相关书目分流需求。"
                ),
                evidence=item,
            )
        )

    idle_total = idle_never + idle_stale
    if idle_total:
        insights.append(
            Insight(
                kind="idle",
                severity="info",
                title=f"{idle_total:,} 册图书近一年零借阅",
                detail=(
                    f"其中从未被借阅 {idle_never:,} 册，最近一次借阅早于 {IDLE_DAYS} 天的 {idle_stale:,} 册。"
                    "可考虑：纳入阅读推广书单、调整架位到显眼区域，或评估后作为剔旧候选。"
                ),
                evidence={
                    "total": idle_total,
                    "never_borrowed": idle_never,
                    "stale": idle_stale,
                    "sample": idle_sample,
                },
            )
        )

    if duplicate_groups:
        insights.append(
            Insight(
                kind="duplicate",
                severity="medium",
                title=f"{duplicate_groups:,} 个书名存在多条馆藏记录",
                detail=(
                    "同书名存在多条记录，通常是复本登记或重复编目。"
                    "若为重复编目，建议合并以免检索结果重复；若为复本，建议在记录中区分册次。"
                ),
                evidence={"count": duplicate_groups, "sample": duplicate_sample},
            )
        )

    # NOTE: this function deliberately does **not** emit `category_gap`.
    #
    # A demand-side gap needs a meaningful borrowing sample. This analyser can only see
    # `borrowing_records`, which holds a handful of seeded rows — against a 453k-row
    # catalogue that produced ratios like 48512× for the demo books' categories:
    # arithmetically valid and completely meaningless. Worse, it *overwrote* the five
    # genuine gaps that the open-data import had computed from 36,908 real borrowing
    # records.
    #
    # So `category_gap` / `borrowed_hot` are owned by `lib_book_service` (the import),
    # and this analyser owns `purchase` / `idle` / `duplicate`, which are derivable from
    # the relational tables alone. `run_analysis` therefore replaces only its own kinds.
    # If a demand analysis is ever added back here it must apply both guards that
    # `lib_book_service.build_demand_insights` uses: a minimum numerator
    # (MIN_DEMAND_ROWS) and a minimum denominator (MIN_HOLDINGS).
    return insights


# ============================================================
# 编排
# ============================================================


async def run_analysis(session: AsyncSession, *, persist: bool = True) -> list[Insight]:
    """Analyse holdings and (optionally) store the insights.

    Reads only aggregates; never loads the catalogue into memory. See the module
    docstring for why that matters.
    """
    now = datetime.now(UTC)
    window_start = now - timedelta(days=ACTIVE_DAYS)
    idle_cutoff = now - timedelta(days=IDLE_DAYS)

    holdings = await _holdings_by_category(session)
    demand = await _demand_by_category(session)
    idle_never, idle_stale = await _idle_counts(session, idle_cutoff)
    duplicate_groups, duplicate_sample = await _duplicate_titles(session)
    hot = await _hot_low_supply(session, window_start)

    # Bounded sample of idle books, for the evidence panel only.
    idle_sample_rows = (
        await session.execute(
            select(Book.id, Book.title, Book.category)
            .where(~select(BorrowingRecord.id).where(BorrowingRecord.book_id == Book.id).exists())
            .limit(SAMPLE_SIZE)
        )
    ).all()
    idle_sample = [{"book_id": row[0], "title": row[1], "category": row[2]} for row in idle_sample_rows]

    insights = build_insights(
        holdings=holdings,
        demand=demand,
        hot_low_supply=hot,
        idle_never=idle_never,
        idle_stale=idle_stale,
        idle_sample=idle_sample,
        duplicate_groups=duplicate_groups,
        duplicate_sample=duplicate_sample,
    )

    if persist:
        from sqlalchemy import delete

        # Replace only the kinds this analyser produces. `category_gap` and
        # `borrowed_hot` come from the open-data import (36,908 real borrowings) and
        # must survive a recompute here — wiping them replaced five genuine purchase
        # gaps with five meaningless ones derived from 7 seeded borrowings.
        await session.execute(delete(CollectionInsight).where(CollectionInsight.kind.in_(OWNED_KINDS)))
        for insight in insights:
            session.add(
                CollectionInsight(
                    kind=insight.kind,
                    severity=insight.severity,
                    title=insight.title,
                    detail=insight.detail,
                    evidence=insight.evidence,
                )
            )
        await session.commit()

    return insights


async def load_persisted(session: AsyncSession) -> list[CollectionInsight]:
    result = await session.execute(
        select(CollectionInsight).order_by(CollectionInsight.severity.desc(), CollectionInsight.id)
    )
    return list(result.scalars().all())


async def summary_counts(session: AsyncSession) -> dict:
    rows = (
        await session.execute(
            select(CollectionInsight.kind, func.count(CollectionInsight.id)).group_by(CollectionInsight.kind)
        )
    ).all()
    return dict(rows)

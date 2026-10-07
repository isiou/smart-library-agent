"""馆藏管理智能体（Tier 2.7）。

赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点、破损检测」。

「破损检测」需要 RFID/图像硬件，本项目是纯软件系统，因此这里把「盘点」重新定义为
**数据侧盘点**——用借阅与馆藏数据发现真实的馆藏问题。以下每一项都是图书馆实际会用来
做采购与剔旧决策的指标，而且全部基于库里已有的数据。

本模块只产出三类洞察（``OWNED_KINDS``）：

  * ``purchase``   高需求低供给：窗口内借阅次数达到阈值但复本不足 → 建议采购
  * ``idle``       长期零借阅 → 复本冗余或需要阅读推广介入
  * ``duplicate``  同书名多记录 → 编目重复

需求侧缺口 ``category_gap`` 与 ``borrowed_hot`` **不属于本模块**，它们归开放数据导入
（``lib_book_service``）所有：那两条结论要有真实借阅样本（36,908 条）才成立，而本模块
只看得到 ``borrowing_records`` 里的少量种子记录。因此重算只替换 ``OWNED_KINDS``，
不碰导入方的结论 —— 混淆两者曾把基于 36,908 条真实借阅的缺口覆盖成基于 7 条种子借阅的
荒谬结果（48512×，算术正确、毫无意义）。

判定阈值集中在模块常量里，并通过 ``GET /api/v1/insights/thresholds`` 暴露以便复核。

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

现在每个查询的结果集都是**常数级**（闲置/重复是标量，采购候选 ≤ 20 本），
只做聚合与 JOIN，不把整表搬进内存。阈值与判定逻辑保持不变，仍然集中在模块常量里
以便复核。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database.models import Book, BorrowingRecord, CollectionInsight


logger = logging.getLogger(__name__)

# 判定阈值 —— 与空间分析一样做成模块常量，便于按馆调整而不碰逻辑。
IDLE_DAYS = 365  # 超过一年没被借过视为闲置
ACTIVE_DAYS = 180  # 统计窗口
HIGH_DEMAND_BORROWS = 2  # 窗口内借阅次数达到此值视为高需求
LOW_COPIES = 1  # 复本数低于此值视为供给不足
# 上限刻意压小：洞察列表是给人看的，而结果集有界才保证这个端点不会把整个馆藏读进内存。
MAX_PURCHASE_INSIGHTS = 10
SAMPLE_SIZE = 8

# 本分析器负责（因而在重算时替换）的类别。
# `category_gap` / `borrowed_hot` 归开放数据导入所有 —— 见 build_insights。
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
    hot_low_supply: list[dict],
    idle_never: int,
    idle_stale: int,
    idle_sample: list[dict],
    duplicate_groups: int,
    duplicate_sample: list[dict],
) -> list[Insight]:
    """把聚合结果拼成洞察，无数据库访问。

    只做汇总与措辞：所有数字都由调用方（``run_analysis``）用 SQL 聚合算好，
    这里不查询、不改判阈值。判定阈值见 ``GET /api/v1/insights/thresholds``。
    本函数不产出 ``category_gap`` —— 那条归开放数据导入所有，见模块 docstring。
    """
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

    # 注意：本函数**刻意不产出** `category_gap`。
    #
    # 需求侧缺口需要像样的借阅样本。本分析器只看得到 `borrowing_records`，里面只有寥寥
    # 几条种子记录；对 45 万册的馆藏算出来的倍率能到 48512× —— 算术正确，毫无意义。
    # 更糟的是它会**覆盖**开放数据导入用 36,908 条真实借阅算出的那五条真实缺口。
    #
    # 所以 `category_gap` / `borrowed_hot` 归 `lib_book_service`（导入）所有，本分析器
    # 只拥有 `purchase` / `idle` / `duplicate`，这三类仅凭关系表就能推导。`run_analysis`
    # 因此只替换自己负责的类别。
    # 若将来在这里重新加入需求侧分析，必须同时套用
    # `lib_book_service.build_demand_insights` 的两道闸门：分子下限（MIN_DEMAND_ROWS）
    # 与分母下限（MIN_HOLDINGS）。
    return insights


# ============================================================
# 编排
# ============================================================


async def run_analysis(
    session: AsyncSession,
    *,
    persist: bool = True,
    kinds: tuple[str, ...] | None = None,
) -> list[Insight]:
    """分析馆藏并（可选）落库。

    只读聚合值，绝不把馆藏目录读进内存 —— 原因见模块 docstring。

    `kinds` 限定本次计算与替换的范围（`None` = 全部 `OWNED_KINDS`）。
    限定是**真的限定**：被排除的类别既不会重算，也不会在落库时被删除重建，
    所以 `kind=purchase` 的一次刷新不会顺带覆盖闲置与编目结论。
    """
    owned = tuple(k for k in (kinds if kinds is not None else OWNED_KINDS) if k in OWNED_KINDS)

    now = datetime.now(UTC)
    window_start = now - timedelta(days=ACTIVE_DAYS)
    idle_cutoff = now - timedelta(days=IDLE_DAYS)

    idle_never, idle_stale = await _idle_counts(session, idle_cutoff)
    duplicate_groups, duplicate_sample = await _duplicate_titles(session)
    hot = await _hot_low_supply(session, window_start)

    # 闲置图书的有界样例，只用于依据面板。
    idle_sample_rows = (
        await session.execute(
            select(Book.id, Book.title, Book.category)
            .where(~select(BorrowingRecord.id).where(BorrowingRecord.book_id == Book.id).exists())
            .limit(SAMPLE_SIZE)
        )
    ).all()
    idle_sample = [{"book_id": row[0], "title": row[1], "category": row[2]} for row in idle_sample_rows]

    insights = [
        i
        for i in build_insights(
            hot_low_supply=hot,
            idle_never=idle_never,
            idle_stale=idle_stale,
            idle_sample=idle_sample,
            duplicate_groups=duplicate_groups,
            duplicate_sample=duplicate_sample,
        )
        if i.kind in owned
    ]

    if persist and owned:
        from sqlalchemy import delete

        # 只替换本次负责的类别。`category_gap` 与 `borrowed_hot` 来自开放数据导入
        # （36,908 条真实借阅），必须能在重算后存活 —— 曾经在这里被清掉，于是
        # 五条真实的采购缺口被换成基于 7 条种子借阅算出的、毫无意义的五条。
        await session.execute(delete(CollectionInsight).where(CollectionInsight.kind.in_(owned)))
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

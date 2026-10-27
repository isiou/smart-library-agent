"""馆藏分析：从借阅与馆藏数据产出采购、闲置与编目重复洞察（Tier 2.7）。

赛题方向原文是「（三）1 馆藏管理智能体：智能采购建议、自动盘点、破损检测」。
「破损检测」需要 RFID 或图像硬件，本项目是纯软件系统，因此这里的「盘点」指数据侧
盘点 —— 用借阅与馆藏数据发现真实的馆藏问题。每一项都是图书馆实际会用来做采购与
剔旧决策的指标，且全部基于库里已有的数据。

本模块只产出三类洞察（`OWNED_KINDS`）：

  - `purchase`：高需求低供给，窗口内借阅次数达到阈值但复本不足，建议采购；
  - `idle`：长期零借阅，复本冗余或需要阅读推广介入；
  - `duplicate`：同书名多记录，编目重复。

需求侧缺口 `category_gap` 与 `borrowed_hot` 不属于本模块，归开放数据导入
（`lib_book_service`）所有：那两条结论要有真实借阅样本（36,908 条）才成立，而本模块
只看得到 `borrowing_records` 里的少量种子记录。因此重算只替换 `OWNED_KINDS`，
不碰导入方的结论。

判定阈值集中在模块常量里，并通过 `GET /api/v1/insights/thresholds` 暴露以便复核。

所有查询只做 SQL 聚合与 JOIN，结果集大小与馆藏规模无关（闲置与重复是标量，
采购候选不超过 20 本）。
回归绊线：`books` 导入开放数据后有 453,233 行，把整张表读进 Python（`select(Book)`）
会实例化 45 万个 ORM 对象、进程内存涨到约 3 GB，且分析期间事务一直打开，
数据库被锁到连登录的用户查询都报 database is locked。同理，逐条借阅在结果里
线性找匹配书目是 O(借阅记录数 × 馆藏数)，借阅表增长后就是分钟级。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database.models import Book, BorrowingRecord, CollectionInsight
from app.utils.datetimes import now_local_naive
from app.utils.sql import severity_rank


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
# `OWNED_KINDS` 从 `KIND_DEFINITIONS` 派生，避免类别归属出现第二份清单。


@dataclass(frozen=True)
class KindDefinition:
    """分析类别的展示与归属元数据。前端只渲染这里返回的文案。"""

    key: str
    label: str
    source: str  # owned / open
    order: int
    hint: str
    description: str
    empty_text: str
    recompute_hint: str

    @property
    def source_label(self) -> str:
        return "开放数据" if self.source == "open" else "本系统分析"

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "source": self.source,
            "source_label": self.source_label,
            "order": self.order,
            "hint": self.hint,
            "description": self.description,
            "empty_text": self.empty_text,
            "recompute_hint": self.recompute_hint,
        }


KIND_DEFINITIONS: tuple[KindDefinition, ...] = (
    KindDefinition(
        key="purchase",
        label="采购建议",
        source="owned",
        order=1,
        hint="近窗口借阅多，但馆内复本少",
        description="统计窗口内借阅达到阈值、但馆内复本不足的书目",
        empty_text="没有同时满足高需求与低复本的书目",
        recompute_hint="重新计算本系统负责的分析类别",
    ),
    KindDefinition(
        key="idle",
        label="闲置盘点",
        source="owned",
        order=2,
        hint="近一年零借阅，适合推广或剔旧评估",
        description="长期零借阅的图书构成，可用于阅读推广、架位调整或剔旧评估",
        empty_text="没有长期零借阅记录",
        recompute_hint="重新计算本系统负责的分析类别",
    ),
    KindDefinition(
        key="duplicate",
        label="编目重复",
        source="owned",
        order=3,
        hint="同书名多条记录，需要人工核对是复本还是重复编目",
        description="同书名存在多条馆藏记录，需要核对是复本登记还是重复编目",
        empty_text="没有同书名多记录",
        recompute_hint="重新计算本系统负责的分析类别",
    ),
    KindDefinition(
        key="category_gap",
        label="供需缺口",
        source="open",
        order=4,
        hint="分类借阅占比明显高于馆藏占比",
        description="借阅占比高于馆藏占比的分类，倍率越高缺口越大",
        empty_text="当前没有达到阈值的结构性缺口",
        recompute_hint="该类由开放数据导入维护，需重新导入后更新",
    ),
    KindDefinition(
        key="borrowed_hot",
        label="热门借阅",
        source="open",
        order=5,
        hint="开放借阅数据中的高频题名，可供推广与采购参考",
        description="开放借阅数据中的高频题名，可作为阅读推广与采购参考",
        empty_text="暂无热门借阅数据",
        recompute_hint="该类由开放数据导入维护，需重新导入后更新",
    ),
)

OWNED_KINDS = tuple(kind.key for kind in KIND_DEFINITIONS if kind.source == "owned")


def kind_definitions() -> list[dict]:
    return [kind.to_dict() for kind in KIND_DEFINITIONS]


def ownership_note() -> str:
    owned = "、".join(kind.label for kind in KIND_DEFINITIONS if kind.source == "owned")
    imported = "、".join(kind.label for kind in KIND_DEFINITIONS if kind.source == "open")
    return f"{owned}由本系统分析；{imported}来自开放数据导入，重新分析不会改动它们"


LIMITATION_NOTE = "「自动盘点」仅基于借阅与馆藏数据，不含馆内阅览、破损与丢失；实体盘点需要 RFID 或图像硬件"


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


# SQL 聚合（结果集恒定大小，不随馆藏规模增长）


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
            .where(
                BorrowingRecord.borrowed_at.is_not(None),
                BorrowingRecord.borrowed_at >= window_start,
            )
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


# 纯函数：把聚合结果转成洞察（可单测，无 IO）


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

    只做汇总与措辞：所有数字都由调用方（`run_analysis`）用 SQL 聚合算好，
    这里不查询、不改判阈值。判定阈值见 `GET /api/v1/insights/thresholds`。
    本函数不产出 `category_gap` —— 那条归开放数据导入所有，见模块 docstring。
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
                    f"但馆内仅 {item['copies']} 册（复本数不高于 {LOW_COPIES}）。"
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
                    "样例仅用于核对，不代表优先级。"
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

    # 这里不产出 `category_gap`：需求侧缺口需要像样的借阅样本，而 `borrowing_records`
    # 里只有寥寥几条种子记录，对 45 万册馆藏算出的倍率能到 48512× —— 算术正确、
    # 毫无意义，还会覆盖开放数据导入用 36,908 条真实借阅算出的那几条真实缺口。
    # `category_gap` / `borrowed_hot` 因此归 `lib_book_service`（导入）所有，
    # 本分析器只拥有 `purchase` / `idle` / `duplicate`，这三类仅凭关系表就能推导，
    # `run_analysis` 也只替换自己负责的类别。
    # 若将来在这里重新加入需求侧分析，必须同时套用
    # `lib_book_service.build_demand_insights` 的两道闸门：分子下限（MIN_DEMAND_ROWS）
    # 与分母下限（MIN_HOLDINGS）。
    return insights


# 编排


async def run_analysis(
    session: AsyncSession,
    *,
    persist: bool = True,
    kinds: tuple[str, ...] | None = None,
) -> list[Insight]:
    """分析馆藏，并按 `kinds` 的范围决定是否落库。

    只读聚合值，绝不把馆藏目录读进内存 —— 原因见模块 docstring。

    `kinds` 同时限定聚合查询、洞察构建与落库替换的范围，None 表示全部
    `OWNED_KINDS`。限定是真的限定：只刷新 `purchase` 不会执行闲置与编目那两条
    全表聚合，也不会把已落库的 `idle` 结论删掉重建。
    """
    owned = tuple(k for k in (kinds if kinds is not None else OWNED_KINDS) if k in OWNED_KINDS)

    now = now_local_naive()
    window_start = now - timedelta(days=ACTIVE_DAYS)
    idle_cutoff = now - timedelta(days=IDLE_DAYS)

    hot: list[dict] = []
    idle_never = 0
    idle_stale = 0
    idle_sample: list[dict] = []
    duplicate_groups = 0
    duplicate_sample: list[dict] = []

    if "purchase" in owned:
        hot = await _hot_low_supply(session, window_start)

    if "idle" in owned:
        idle_never, idle_stale = await _idle_counts(session, idle_cutoff)
        # 闲置图书的有界样例，只用于依据面板。
        idle_sample_rows = (
            await session.execute(
                select(Book.id, Book.title, Book.category)
                .where(~select(BorrowingRecord.id).where(BorrowingRecord.book_id == Book.id).exists())
                .limit(SAMPLE_SIZE)
            )
        ).all()
        idle_sample = [{"book_id": row[0], "title": row[1], "category": row[2]} for row in idle_sample_rows]

    if "duplicate" in owned:
        duplicate_groups, duplicate_sample = await _duplicate_titles(session)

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
        # （36,908 条真实借阅），必须能在重算后存活。
        # 回归绊线：这里曾经无条件清表，于是五条真实的采购缺口被换成基于 7 条种子
        # 借阅算出的荒谬结论 —— 算术正确，毫无意义。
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
    # severity 是字符串列，直接排序走字典序（high 会垫底）；用共享的级别序映射。
    result = await session.execute(
        select(CollectionInsight).order_by(severity_rank(CollectionInsight.severity), CollectionInsight.id)
    )
    return list(result.scalars().all())


async def summary_counts(session: AsyncSession) -> dict:
    rows = (
        await session.execute(
            select(CollectionInsight.kind, func.count(CollectionInsight.id)).group_by(CollectionInsight.kind)
        )
    ).all()
    return dict(rows)


async def overview_metrics(session: AsyncSession) -> dict:
    """馆藏与流通总量，供分析页的概览统计使用。

    只做标量聚合，不产出洞察，也不写库。活跃借阅按去重后的书目计数，
    与「借阅次数」分开：前者说明有多少种书在被使用，后者说明使用强度。
    """
    now = now_local_naive()
    window_start = now - timedelta(days=ACTIVE_DAYS)

    total_books = (await session.scalar(select(func.count(Book.id)))) or 0
    active_books = (
        await session.scalar(
            select(func.count(func.distinct(BorrowingRecord.book_id))).where(
                BorrowingRecord.borrowed_at.is_not(None),
                BorrowingRecord.borrowed_at >= window_start,
            )
        )
    ) or 0
    borrow_records = (
        await session.scalar(
            select(func.count(BorrowingRecord.id)).where(
                BorrowingRecord.borrowed_at.is_not(None),
                BorrowingRecord.borrowed_at >= window_start,
            )
        )
    ) or 0
    categories = (
        await session.scalar(
            select(func.count(func.distinct(Book.category))).where(
                Book.category.is_not(None),
                Book.category != "",
            )
        )
    ) or 0

    return {
        "total_books": int(total_books),
        "active_books": int(active_books),
        "borrow_records": int(borrow_records),
        "categories": int(categories),
        "window_days": ACTIVE_DAYS,
    }

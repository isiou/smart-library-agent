"""馆藏分析洞察生成"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.database.models import Book, BorrowingRecord, CollectionInsight
from app.utils.datetimes import now_local_naive
from app.utils.sql import severity_rank


# 洞察判定阈值常量
IDLE_DAYS = 365  # 超过一年未借阅视为闲置的秒数
ACTIVE_DAYS = 180  # 借阅统计窗口天数
HIGH_DEMAND_BORROWS = 2  # 高需求借阅次数阈值
LOW_COPIES = 1  # 供给不足复本数阈值
# 洞察结果集条数上限
MAX_PURCHASE_INSIGHTS = 10
SAMPLE_SIZE = 8


@dataclass(frozen=True)
class KindDefinition:
    """分析类别的展示与归属元数据"""

    key: str
    label: str
    source: str  # 自有与开放数据类别标识
    order: int
    hint: str
    description: str
    empty_text: str
    recompute_hint: str

    @property
    def source_label(self) -> str:
        """来源中文标签

        Returns:
            文本结果
        """
        return "开放数据" if self.source == "open" else "本系统分析"

    def to_dict(self) -> dict:
        """转换为可序列化字典

        Returns:
            字典结果
        """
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
    """返回全部分析类别元数据

    Returns:
        处理结果
    """
    return [kind.to_dict() for kind in KIND_DEFINITIONS]


def ownership_note() -> str:
    """生成类别归属说明文案

    Returns:
        文本结果
    """
    owned = "、".join(kind.label for kind in KIND_DEFINITIONS if kind.source == "owned")
    imported = "、".join(kind.label for kind in KIND_DEFINITIONS if kind.source == "open")
    return f"{owned}由本系统分析；{imported}来自开放数据导入，重新分析不会改动它们"


LIMITATION_NOTE = "「自动盘点」仅基于借阅与馆藏数据，不含馆内阅览、破损与丢失；实体盘点需要 RFID 或图像硬件"


@dataclass
class Insight:
    """馆藏分析洞察条目"""

    kind: str
    title: str
    detail: str
    severity: str = "info"
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """转换为可序列化字典

        Returns:
            字典结果
        """
        return {
            "kind": self.kind,
            "title": self.title,
            "detail": self.detail,
            "severity": self.severity,
            "evidence": self.evidence,
        }


# 固定结果集大小的 SQL 聚合


async def _idle_counts(session: AsyncSession, cutoff: datetime) -> tuple[int, int]:
    """统计从未借阅与长期未借阅数量"""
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
    """统计同名分组数与样例"""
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
    """查询高需求低供给候选书目"""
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


# 聚合结果到洞察的纯函数转换


def build_insights(
    *,
    hot_low_supply: list[dict],
    idle_never: int,
    idle_stale: int,
    idle_sample: list[dict],
    duplicate_groups: int,
    duplicate_sample: list[dict],
) -> list[Insight]:
    """将聚合结果转换为洞察

    Args:
        hot_low_supply: 参数值
        idle_never: 整数结果
        idle_stale: 整数结果
        idle_sample: 参数值
        duplicate_groups: 整数结果
        duplicate_sample: 参数值

    Returns:
        处理结果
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

    return insights


# 分析编排


async def run_analysis(
    session: AsyncSession,
    *,
    persist: bool = True,
    kinds: tuple[str, ...] | None = None,
) -> list[Insight]:
    """分析馆藏并按范围聚合落库

    Args:
        session: 数据库会话
        persist: 是否替换落库结果
        kinds: 计算与替换的类别范围

    Returns:
        处理结果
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
        # 闲置图书的有界样例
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

        # 仅替换本次负责的类别洞察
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
    """按级别顺序读取已落库洞察

    Args:
        session: 会话参数

    Returns:
        处理结果
    """
    # 按严重级别映射排序而非字典序
    result = await session.execute(
        select(CollectionInsight).order_by(severity_rank(CollectionInsight.severity), CollectionInsight.id)
    )
    return list(result.scalars().all())


async def summary_counts(session: AsyncSession) -> dict:
    """按类别统计已落库洞察条数

    Args:
        session: 会话参数

    Returns:
        字典结果
    """
    rows = (
        await session.execute(
            select(CollectionInsight.kind, func.count(CollectionInsight.id)).group_by(CollectionInsight.kind)
        )
    ).all()
    return dict(rows)


async def overview_metrics(session: AsyncSession) -> dict:
    """聚合馆藏与流通总量

    Args:
        session: 会话参数

    Returns:
        字典结果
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

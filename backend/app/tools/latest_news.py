"""最新消息工具：检索官网已发布的最新资讯、通知公告与讲座信息。"""

from __future__ import annotations

from datetime import datetime

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import LatestNews
from app.database.session import async_session
from app.utils.context import get_sources_collector
from app.utils.sql import escape_like


@tool
async def search_latest_news(query: str, category: str = "") -> str:
    """用途：检索图书馆官网最新资讯、通知公告与官网发布的讲座预告。
    适用：用户询问官网新闻、通知公告或官网讲座预告。
    不适用：活动中心的结构化活动与报名用 list_activities；两者笼统问时同轮并用。
    参数：query 为用户问题或关键词；category 取 latest、notice 或 lecture，默认综合检索。
    返回：已审核发布的官网消息，含标题、日期、原文链接与 [参考 N] 编号。
    边界：只返回已发布消息；引用时保留原标题与官方链接，不得编造或改成栏目页。
    """
    normalized = (query or "").strip()[:120]
    category = category.strip().lower()
    if category not in {"", "latest", "notice", "lecture"}:
        return "栏目参数无效，可选最新资讯、通知公告或讲座信息。"
    used_fallback = False
    async with async_session() as session:
        stmt = select(LatestNews).where(LatestNews.status == "published")
        if category:
            stmt = stmt.where(LatestNews.category == category)
        words = [w.strip("，。？?！!、：:；;（）()\"'") for w in normalized.split()]
        words = [w for w in words if len(w) >= 2]
        if words:
            # SQLite 的 LIKE 对 ASCII 大小写不敏感；用 OR 组合各词，既能按短语检索，
            # 又不必把整张表读进 Python。
            terms = [
                or_(
                    LatestNews.title.ilike(f"%{escape_like(w)}%", escape="\\"),
                    LatestNews.summary.ilike(f"%{escape_like(w)}%", escape="\\"),
                )
                for w in words[:5]
            ]
            stmt = stmt.where(or_(*terms))
        rows = (
            await session.scalars(
                stmt.order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc()).limit(6)
            )
        ).all()
        if not rows and words:
            # 笼统的「最近有什么」与问日期的说法常常一个题名关键词都不命中。
            used_fallback = True
            fallback = select(LatestNews).where(LatestNews.status == "published")
            if category:
                fallback = fallback.where(LatestNews.category == category)
            rows = (
                await session.scalars(
                    fallback.order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc()).limit(
                        5
                    )
                )
            ).all()
    if not rows:
        return "暂未在图书馆已发布的最新消息中找到相关内容。可以尝试更换关键词，或查看「最新消息」栏目。"
    collector = get_sources_collector()
    refs: list[int] = []
    if collector is not None:
        refs = collector.add(
            [
                {
                    "collection": "latest_news",
                    "entry_id": row.id,
                    "source": "图书馆官网",
                    "category": row.category,
                    "title": row.title,
                    "source_url": row.source_url,
                }
                for row in rows
            ]
        )
    labels = {"latest": "最新资讯", "notice": "通知公告", "lecture": "讲座信息"}
    if used_fallback:
        # 不能把「最近消息」伪装成关键词命中：用户问的是特定主题。
        lines = ["没有匹配关键词的已发布消息；以下为最近消息，未按关键词匹配："]
    else:
        lines = [f"共找到 {len(rows)} 条已发布的图书馆消息："]
    for position, row in enumerate(rows):
        date = (
            row.published_at.strftime("%Y-%m-%d") if isinstance(row.published_at, datetime) else "日期未注明"
        )
        # 编号同时也是来源面板的序号；不给模型编号，它就无法在正文里标 `[参考 N]`。
        ref = f" [参考 {refs[position]}]" if position < len(refs) else ""
        lines.append(
            f"- [{row.title}]({row.source_url})（{labels.get(row.category, '图书馆消息')}，{date}）{ref}"
            + (f"\n  摘要：{row.summary[:240]}" if row.summary else "")
        )
    return "\n".join(lines)


search_latest_news_tool = search_latest_news

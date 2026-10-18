from __future__ import annotations

from datetime import datetime

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import LatestNews
from app.database.session import async_session
from app.utils.context import get_sources_collector


@tool
async def search_latest_news(query: str, category: str = "") -> str:
    """检索图书馆官网最新资讯、通知公告和讲座信息。

    适用场景：用户询问图书馆官网的新闻、通知公告或官网发布的讲座预告。
    参数：query 为用户问题或关键词；category 可选 latest（最新资讯）、notice（通知公告）、lecture（讲座信息），默认自动综合检索。
    边界：结构化活动目录、报名信息与往期活动请用 list_activities；本工具只查官网已发布消息。
    返回：仅包含已审核发布的官网消息，并附标题、日期及原文链接。
    """
    normalized = (query or "").strip()[:120]
    category = category.strip().lower()
    if category not in {"", "latest", "notice", "lecture"}:
        return "栏目参数无效，可选最新资讯、通知公告或讲座信息。"
    async with async_session() as session:
        stmt = select(LatestNews).where(LatestNews.status == "published")
        if category:
            stmt = stmt.where(LatestNews.category == category)
        words = [w.strip("，。？?！!、：:；;（）()\"'") for w in normalized.split()]
        words = [w for w in words if len(w) >= 2]
        if words:
            # SQLite LIKE is case-insensitive for ASCII; OR keeps phrase search useful
            # without loading the collection into Python.
            terms = [
                or_(LatestNews.title.ilike(f"%{w}%"), LatestNews.summary.ilike(f"%{w}%")) for w in words[:5]
            ]
            stmt = stmt.where(or_(*terms))
        rows = (
            await session.scalars(
                stmt.order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc()).limit(6)
            )
        ).all()
        if not rows and words:
            # Broad discovery and date-like questions may not match a title keyword.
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
    if collector is not None:
        collector.add(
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
    lines = [f"共找到 {len(rows)} 条已发布的图书馆消息："]
    for row in rows:
        date = (
            row.published_at.strftime("%Y-%m-%d") if isinstance(row.published_at, datetime) else "日期未注明"
        )
        lines.append(
            f"- [{row.title}]({row.source_url})（{labels.get(row.category, '图书馆消息')}，{date}）"
            + (f"\n  摘要：{row.summary[:240]}" if row.summary else "")
        )
    return "\n".join(lines)


search_latest_news_tool = search_latest_news

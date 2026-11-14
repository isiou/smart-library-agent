"""最新消息工具：检索官网已发布的最新资讯、通知公告与讲座信息。"""

from __future__ import annotations

from datetime import datetime

from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.database.models import LatestNews
from app.database.session import async_session
from app.tools.arguments import clamp_int, clean_text, tool_guard
from app.utils.context import get_sources_collector
from app.utils.datetimes import as_local_aware, now_local_naive
from app.utils.sql import like_pattern


CATEGORY_LABELS = {"latest": "最新资讯", "notice": "通知公告", "lecture": "讲座信息"}


@tool
@tool_guard("最新消息查询暂时不可用，请稍后重试。")
async def search_latest_news(query: str, category: str = "", limit: int = 6) -> str:
    """
    工具作用：检索图书馆官网已发布的资讯、通知公告与讲座预告。
    使用条件：读者询问官网新闻、通知公告或官网讲座信息时调用。活动中心的结构化活动与报名由 `list_activities` 负责，阅读活动档案由 `list_reading_activities` 负责；读者笼统询问近期活动或讲座时，先取 `get_current_datetime`，再让三个工具在同一轮并用。新闻与通知不是排期活动。
    参数与可选：`query` 为可选关键词或读者问题，留空时返回最近消息；`category` 可取 `latest`、`notice` 或 `lecture`，留空时综合检索；`limit` 为返回条数，范围 1–20，默认 6。
    返回值：返回不超过 `limit` 条已审核发布的官网消息，包含标题、发布日期、原文链接与 `[参考 N]` 编号。
    失败与边界：只返回已发布消息；引用时保留原标题与官方链接，不得编造链接或改用栏目页。关键词无命中时会明确标注为最近消息，不伪装成关键词命中。
    Args:
        query: 检索词
        category: 分类名
        limit: 返回条数上限
    """
    normalized = clean_text(query, max_chars=120)
    category = clean_text(category).lower()
    limit = clamp_int(limit, default=6, minimum=1, maximum=20)
    if category not in {"", "latest", "notice", "lecture"}:
        return "参数错误：`category` 可取 `latest`、`notice` 或 `lecture`。"
    used_fallback = False
    async with async_session() as session:
        stmt = select(LatestNews).where(LatestNews.status == "published")
        if category:
            stmt = stmt.where(LatestNews.category == category)
        words = [w.strip("，。？?！!、：:；;（）()\"'") for w in normalized.split()]
        words = [w for w in words if len(w) >= 2]
        if words:
            # 各词用 OR 组合下推到 SQL LIKE，避免把整张表读进 Python。
            terms = [
                or_(
                    LatestNews.title.ilike(like_pattern(w), escape="\\"),
                    LatestNews.summary.ilike(like_pattern(w), escape="\\"),
                )
                for w in words[:5]
            ]
            stmt = stmt.where(or_(*terms))
        rows = (
            await session.scalars(
                stmt.order_by(LatestNews.published_at.desc().nullslast(), LatestNews.id.desc()).limit(limit)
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
                        limit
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
    today = now_local_naive().strftime("%Y-%m-%d")
    if used_fallback:
        # 不能把「最近消息」伪装成关键词命中：用户问的是特定主题。
        lines = [f"当前日期：{today}。没有匹配关键词的已发布消息；以下为最近消息，未按关键词匹配："]
    else:
        lines = [f"当前日期：{today}。共找到 {len(rows)} 条已发布的图书馆消息："]
    for position, row in enumerate(rows):
        date = (
            row.published_at.strftime("%Y-%m-%d") if isinstance(row.published_at, datetime) else "日期未注明"
        )
        # 编号同时也是来源面板的序号；不给模型编号，它就无法在正文里标 `[参考 N]`。
        ref = f" [参考 {refs[position]}]" if position < len(refs) else ""
        lines.append(
            f"- [{row.title}]({row.source_url})（{CATEGORY_LABELS.get(row.category, '图书馆消息')}，{date}）{ref}"
            + (f"\n  摘要：{row.summary[:240]}" if row.summary else "")
        )
    return "\n".join(lines)


@tool
@tool_guard("消息详情查询暂时不可用，请稍后重试。")
async def get_latest_news_detail(news_id: int) -> str:
    """
    工具作用：读取一条已发布的图书馆官网消息全文。
    使用条件：读者从最新消息列表或搜索结果中选定一条，追问全文、具体条款或通知细节时调用。只需要目录或搜索时改用 `search_latest_news`。
    参数与可选：`news_id` 为必填消息编号。
    返回值：返回消息标题、栏目、发布日期、摘要、正文、原文链接与 `[参考 N]` 编号。
    失败与边界：只返回已发布消息；未发布、已撤下或不存在的消息按不存在处理；引用时保留官网原文链接。
    """
    value = clamp_int(news_id, default=0, minimum=1, maximum=2_000_000_000)
    if not value:
        return "参数错误：请提供有效的消息编号。"

    async with async_session() as session:
        item = await session.get(LatestNews, value)
    if item is None or item.status != "published":
        return "未找到该消息。"

    collector = get_sources_collector()
    ref = None
    if collector is not None:
        assigned = collector.add(
            [
                {
                    "collection": "latest_news",
                    "entry_id": item.id,
                    "source": "图书馆官网",
                    "category": item.category,
                    "title": item.title,
                    "source_url": item.source_url,
                }
            ]
        )
        ref = assigned[0] if assigned else None

    published = as_local_aware(item.published_at)
    lines = [
        f"【{CATEGORY_LABELS.get(item.category, '图书馆消息')}】{item.title}",
        f"发布日期：{published.strftime('%Y-%m-%d') if published else '日期未注明'}",
        f"原文链接：{item.source_url}",
    ]
    if ref is not None:
        lines.append(f"参考编号：[参考 {ref}]")
    if item.summary:
        lines.extend(["", "摘要：", item.summary])
    if item.content:
        content = item.content.strip()
        if len(content) > 3000:
            content = content[:3000].rstrip() + "……"
        lines.extend(["", "正文：", content])
    lines.append("")
    lines.append("以上内容来自图书馆官网；引用时请保留原标题与原文链接。")
    return "\n".join(lines)

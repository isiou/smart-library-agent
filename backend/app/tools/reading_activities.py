"""阅读活动档案工具：按专题检索官网阅读活动文章，并返回可用专题。

这是文章档案，不是排期活动。`published_at` 只是文章发布日期，活动时间与报名
必须回到原文核对；排期活动与报名仍由 `list_activities` 负责。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool
from sqlalchemy import func, or_, select

from app import config
from app.database.models import ReadingArticle
from app.database.session import async_session
from app.utils.context import get_sources_collector
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

_MAX_ROWS = 20
_DEFAULT_ROWS = 8


def resolve_project(value: str, projects: list[tuple[str, str]]) -> tuple[str, str] | None:
    """按专题 key、完整标题或包含关系解析专题；空输入返回 None。"""
    text = (value or "").strip().lower()
    if not text:
        return None
    for key, label in projects:
        if text in {key.lower(), label.lower()}:
            return key, label
    for key, label in projects:
        normalized = label.lower()
        if text in normalized or normalized in text:
            return key, label
    return None


def _project_catalog(rows: list[tuple[str, str, int]]) -> str:
    return "\n".join(f"- {label}（{count} 篇）" for _key, label, count in rows)


def _date_label(item: ReadingArticle) -> str:
    return item.published_at.strftime("%Y-%m-%d") if item.published_at else "日期未注明"


async def _load_projects(session) -> list[tuple[str, str, int]]:
    rows = (
        await session.execute(
            select(ReadingArticle.project_key, ReadingArticle.project_label, func.count(ReadingArticle.id))
            .group_by(ReadingArticle.project_key, ReadingArticle.project_label)
            .order_by(func.count(ReadingArticle.id).desc(), ReadingArticle.project_label)
        )
    ).all()
    return [(key, label, count) for key, label, count in rows]


@tool
async def list_reading_activities(project: str = "", query: str = "", limit: int = 8) -> str:
    """用途：按专题检索图书馆官网的阅读活动档案文章。
    适用：用户询问读书节、阅读推广专题、讲座回顾、比赛或往期阅读活动文章。
    不适用：活动中心的排期活动与报名用 list_activities；官网新闻/通知用 search_latest_news。
    参数：project 为专题名称或 key，留空返回专题列表与最近文章；query 为标题/摘要关键词；limit 最多 20。
    返回：专题列表，或匹配文章的标题、专题、发布日期、摘要与原文链接。
    边界：文章发布日期不是活动开始时间；活动时间、地点与报名以原文为准，不得编造成排期活动。
    """
    if not config.ONLINE_DATA_ENABLED:
        return "官网内容同步未启用，阅读活动档案暂不可用；活动中心的排期活动仍可查询。"

    limit = max(1, min(int(limit or _DEFAULT_ROWS), _MAX_ROWS))
    keyword = (query or "").strip()[:100]
    normalized_project = (project or "").strip()

    try:
        async with async_session() as session:
            project_rows = await _load_projects(session)
            if not project_rows:
                return "阅读活动档案为空。请先在同步管理中执行官网内容同步。"

            projects = [(key, label) for key, label, _count in project_rows]
            selected = resolve_project(normalized_project, projects)
            if normalized_project and selected is None:
                return f"没有找到专题「{normalized_project}」。可用专题：\n" + _project_catalog(project_rows)

            stmt = select(ReadingArticle)
            if selected is not None:
                stmt = stmt.where(ReadingArticle.project_key == selected[0])

            words = [word.strip("，。？?！!、：:；;（）()\"'") for word in keyword.split()]
            words = [word for word in words if len(word) >= 2][:5]
            if words:
                terms = [
                    or_(
                        ReadingArticle.title.ilike(f"%{escape_like(word)}%", escape="\\"),
                        ReadingArticle.summary.ilike(f"%{escape_like(word)}%", escape="\\"),
                    )
                    for word in words
                ]
                stmt = stmt.where(or_(*terms))

            total = (await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0
            rows = (
                await session.scalars(
                    stmt.order_by(
                        ReadingArticle.published_at.desc(),
                        ReadingArticle.id.desc(),
                    ).limit(limit)
                )
            ).all()

            if not rows:
                scope = f"专题「{selected[1]}」" if selected else "全部专题"
                suffix = f"（关键词「{keyword}」）" if keyword else ""
                return f"{scope}没有匹配的阅读活动文章{suffix}。可用专题：\n" + _project_catalog(project_rows)

            source_items = [
                {
                    "collection": "web",
                    "entry_id": item.id,
                    "source": "微信公众号" if item.is_external else "图书馆官网",
                    "category": item.project_label,
                    "title": item.title,
                    "source_url": item.source_url,
                }
                for item in rows
            ]

        collector = get_sources_collector()
        refs = collector.add(source_items) if collector is not None else []

        lines: list[str] = []
        if selected is None and not keyword:
            lines.append(
                f"共 {sum(count for _key, _label, count in project_rows)} 篇阅读活动文章，"
                f"{len(project_rows)} 个专题："
            )
            lines.append(_project_catalog(project_rows))
            lines.append("")
            lines.append("最近文章：")
        else:
            scope = f"专题「{selected[1]}」" if selected else "全部专题"
            suffix = f"，关键词「{keyword}」" if keyword else ""
            lines.append(f"{scope}{suffix}共 {total} 篇，显示前 {len(rows)} 篇：")

        for position, item in enumerate(rows):
            ref = f" [参考 {refs[position]}]" if position < len(refs) else ""
            lines.append(
                f"- [{item.title}]({item.source_url})（{item.project_label}，{_date_label(item)}）{ref}"
            )
            if item.summary:
                lines.append(f"  摘要：{item.summary[:180]}")
        lines.append("")
        lines.append("以上为官网文章档案；发布日期不是活动开始时间，活动时间与报名以原文为准。")
        return "\n".join(lines)
    except Exception:
        # 工具返回文本会进入模型上下文，不能带 SQL、文件路径等内部细节。
        logger.exception("list_reading_activities tool failed")
        return "阅读活动查询失败，请稍后重试。"


list_reading_activities_tool = list_reading_activities

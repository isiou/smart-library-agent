"""公众号文章抓取导入与同步"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Activity, User
from app.services.activity.common import (
    MAX_IMPORT_URLS,
    SOURCE_WECHAT_IMPORT,
    SOURCE_WECHAT_SYNC,
)
from app.services.activity.parsing import extract_activity_fields
from app.services.wechat import WechatProviderError, get_provider
from app.utils.datetimes import as_local_iso


logger = logging.getLogger(__name__)


async def _existing_source_urls(session: AsyncSession, urls: list[str]) -> set[str]:
    """已导入文章的 URL 集合"""
    if not urls:
        return set()
    rows = (
        (await session.execute(select(Activity.source_url).where(Activity.source_url.in_(urls))))
        .scalars()
        .all()
    )
    return {r for r in rows if r}


async def import_from_urls(
    session: AsyncSession,
    urls: list[str],
    *,
    user: User | None = None,
    kind: str = "",
) -> dict:
    """抓取公众号链接并导入草稿活动

    Args:
        session: 会话参数
        urls: 链接参数
        user: 用户参数
        kind: 文本结果

    Returns:
        字典结果
    """

    cleaned = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if len(cleaned) > MAX_IMPORT_URLS:
        cleaned = cleaned[:MAX_IMPORT_URLS]

    already = await _existing_source_urls(session, cleaned)
    imported: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []

    semaphore = asyncio.Semaphore(5)

    async def fetch_one(url: str) -> tuple[str, str | None, Exception | None]:
        """抓取one信息

        Args:
            url: 文本结果

        Returns:
            处理结果
        """
        async with semaphore:
            try:
                return url, await _scrape(url), None
            except Exception as exc:
                return url, None, exc

    to_fetch = [url for url in cleaned if url not in already]
    fetched = {
        url: (text, error)
        for url, text, error in await asyncio.gather(*(fetch_one(value) for value in to_fetch))
    }

    for url in cleaned:
        if url in already:
            skipped.append({"url": url, "reason": "已导入过"})
            continue
        text, error = fetched[url]
        if error is not None:
            logger.warning("活动文章抓取失败（%s）", type(error).__name__)
            failed.append({"url": url, "reason": "抓取失败，请检查链接或稍后重试"})
            continue
        if not text or not text.strip():
            failed.append({"url": url, "reason": "未取到正文"})
            continue

        article = {"title": _title_from(text, url), "content": text, "url": url}
        fields = extract_activity_fields(article)
        payload = {
            "title": fields["title"],
            "summary": fields["summary"],
            "content": fields["content"],
            # 分别保存原文与整理结果
            "content_raw": text,
            # 标记活动为待整理状态
            "refine_status": "pending",
            "start_at": fields["start_at"],
            "location": fields["location"],
            "organizer": fields["organizer"],
            "kind": kind or fields["kind"],
            "source": SOURCE_WECHAT_IMPORT,
            "source_url": url,
            "cover_image_url": fields["cover_image_url"],
            # 抓取内容以草稿状态入库
            "status": "draft",
            "created_by": user.id if user else None,
        }
        activity = Activity(**payload)
        session.add(activity)
        await session.flush()
        imported.append(
            {
                "id": activity.id,
                "title": activity.title,
                "kind": activity.kind,
                "start_at": as_local_iso(activity.start_at),
                "location": activity.location,
                "needs_review": fields["needs_review"],
            }
        )

    await session.commit()
    return {
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
        "total": len(cleaned),
    }


async def _scrape(url: str) -> str:
    """抓取公众号正文"""
    from app.services.document_service import DocumentService

    return await asyncio.to_thread(DocumentService.scrape_wechat_url, url)


def _title_from(text: str, url: str) -> str:
    """从正文提取标题"""
    for line in (text or "").splitlines():
        line = line.strip()
        if len(line) >= 4:
            return line[:120]
    return url


async def sync_from_wechat(
    session: AsyncSession,
    account: str = "",
    *,
    limit: int = 10,
    user: User | None = None,
) -> dict:
    """通过提供方拉取公众号内容

    Args:
        session: 会话参数
        account: 文本结果
        limit: 整数结果
        user: 用户参数

    Returns:
        字典结果

    Raises:
        WechatProviderError: 异常情形
    """
    provider = get_provider()
    if not provider.is_configured():
        raise WechatProviderError(provider.configuration_hint())

    articles = await provider.fetch_articles(account, limit)
    urls = [a.url for a in articles if a.url]
    already = await _existing_source_urls(session, urls)

    imported: list[dict] = []
    skipped: list[dict] = []
    for article in articles:
        if not article.url:
            continue
        if article.url in already:
            skipped.append({"url": article.url, "reason": "已导入过"})
            continue
        fields = extract_activity_fields(
            {
                "title": article.title,
                "content": article.content,
                "url": article.url,
                "cover_image_url": article.cover_image_url,
            }
        )
        activity = Activity(
            title=fields["title"],
            summary=fields["summary"],
            content=fields["content"],
            content_raw=article.content or "",
            refine_status="pending",
            start_at=fields["start_at"],
            location=fields["location"],
            organizer=fields["organizer"],
            kind=fields["kind"],
            source=SOURCE_WECHAT_SYNC,
            source_url=article.url[:500],
            cover_image_url=fields["cover_image_url"][:500],
            # 抓取内容以草稿状态入库
            status="draft",
            created_by=user.id if user else None,
        )
        session.add(activity)
        await session.flush()
        imported.append(
            {
                "id": activity.id,
                "title": activity.title,
                "needs_review": fields["needs_review"],
            }
        )

    await session.commit()
    return {
        "imported": imported,
        "skipped": skipped,
        "failed": [],
        "total": len(articles),
    }

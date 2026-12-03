"""活动、最新消息、特藏详情、学人档案与特藏展览工具"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import delete

from app.database.models import Exhibition, LatestNews, SpecialCollectionItem
from app.database.session import async_session
from app.utils.context import current_user_id


@contextmanager
def _as_user(user_id: int | None):
    """临时设置当前用户上下文"""
    token = current_user_id.set(user_id)
    try:
        yield
    finally:
        current_user_id.reset(token)


def _insert_news(*, status: str, title: str, content: str, source_url: str) -> int:
    """插入最新消息行并返回 id"""

    async def run() -> int:
        """插入消息的协程"""
        async with async_session() as session:
            row = LatestNews(
                category="notice",
                title=title,
                summary="摘要",
                content=content,
                source_url=source_url,
                published_at=datetime(2026, 1, 2, 9, 0),
                status=status,
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _cleanup_news(source_url: str) -> None:
    """按 source_url 删除测试消息"""

    async def run():
        """删除消息的协程"""
        async with async_session() as session:
            await session.execute(
                delete(LatestNews).where(LatestNews.source_url == source_url)
            )
            await session.commit()

    asyncio.run(run())


def _insert_special(*, title: str, content: str, status: str, source_url: str) -> int:
    """插入特藏行并返回 id"""

    async def run() -> int:
        """插入特藏的协程"""
        async with async_session() as session:
            row = SpecialCollectionItem(
                title=title,
                collection_type="other",
                content=content,
                source_url=source_url,
                status=status,
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _cleanup_special(title: str) -> None:
    """按标题删除测试特藏"""

    async def run():
        """删除特藏的协程"""
        async with async_session() as session:
            await session.execute(
                delete(SpecialCollectionItem).where(
                    SpecialCollectionItem.title == title
                )
            )
            await session.commit()

    asyncio.run(run())


def _insert_scholar(*, title: str) -> int:
    """插入学人档案行并返回 id"""

    async def run() -> int:
        """插入学人档案的协程"""
        async with async_session() as session:
            row = SpecialCollectionItem(
                title=title,
                collection_type="hongshu",
                content="题名一 | Plos One | 2011\n题名二 | Nature | 2019",
                source_url="libdata:scholar:" + title,
                status="completed",
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _insert_exhibition(*, title: str, status: str) -> int:
    """插入展览行并返回 id"""

    async def run() -> int:
        """插入展览的协程"""
        async with async_session() as session:
            row = Exhibition(
                title=title,
                subtitle="副标题",
                period="宋元至当代",
                theme="闽南文化",
                narrative="展览叙事",
                tags=["闽南", "海丝"],
                stops=[{"item_id": 1, "title": "展项"}],
                status=status,
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _cleanup_exhibition(title: str) -> None:
    """按标题删除测试展览"""

    async def run():
        """删除展览的协程"""
        async with async_session() as session:
            await session.execute(delete(Exhibition).where(Exhibition.title == title))
            await session.commit()

    asyncio.run(run())


def test_get_activity_detail_reads_published_activity(make_activity):
    """活动详情工具读取已发布活动的完整内容"""
    from app.tools.activity import get_activity_detail

    activity = make_activity(
        title="详情工具活动",
        content="完整活动正文",
        summary="活动摘要",
        registration_url="https://example.com/signup",
    )
    with _as_user(1):
        output = asyncio.run(
            get_activity_detail.ainvoke({"activity_id": activity["id"]})
        )

    assert "详情工具活动" in output
    assert "完整活动正文" in output
    assert "活动摘要" in output
    assert "https://example.com/signup" in output


def test_get_activity_detail_hides_draft(make_activity):
    """草稿活动对详情工具表现为不存在"""
    from app.tools.activity import get_activity_detail

    draft = make_activity(title="草稿详情活动", status="draft")
    with _as_user(1):
        output = asyncio.run(get_activity_detail.ainvoke({"activity_id": draft["id"]}))

    assert "未找到该活动" in output


def test_get_activity_detail_requires_login(make_activity):
    """活动详情工具对游客提示登录"""
    from app.tools.activity import get_activity_detail

    activity = make_activity(title="未登录详情活动")
    with _as_user(None):
        output = asyncio.run(
            get_activity_detail.ainvoke({"activity_id": activity["id"]})
        )

    assert "需要登录" in output


def test_get_latest_news_detail_reads_published_only():
    """消息详情工具只读已发布消息"""
    from app.tools.latest_news import get_latest_news_detail

    title = "探针最新消息"
    suffix = uuid.uuid4().hex[:8]
    published_url = f"https://library.xujc.com/probe/{suffix}-published.htm"
    pending_url = f"https://library.xujc.com/probe/{suffix}-pending.htm"
    published_id = _insert_news(
        status="published", title=title, content="消息正文", source_url=published_url
    )
    pending_id = _insert_news(
        status="pending",
        title=title + "待审",
        content="待审正文",
        source_url=pending_url,
    )
    try:
        output = asyncio.run(get_latest_news_detail.ainvoke({"news_id": published_id}))
        pending = asyncio.run(get_latest_news_detail.ainvoke({"news_id": pending_id}))
        assert "探针最新消息" in output
        assert "消息正文" in output
        assert "未找到该消息" in pending
    finally:
        _cleanup_news(published_url)
        _cleanup_news(pending_url)


def test_get_special_collection_detail_hides_archived():
    """归档特藏对详情工具表现为不存在"""
    from app.tools.special_collection import get_special_collection_detail

    active_title = "探针特藏详情"
    archived_title = "探针归档特藏"
    active_id = _insert_special(
        title=active_title,
        content="特藏正文",
        status="completed",
        source_url="demo:wikidata:Q123",
    )
    archived_id = _insert_special(
        title=archived_title,
        content="归档正文",
        status="archived",
        source_url="https://example.com/archived",
    )
    try:
        output = asyncio.run(
            get_special_collection_detail.ainvoke({"collection_item_id": active_id})
        )
        archived = asyncio.run(
            get_special_collection_detail.ainvoke({"collection_item_id": archived_id})
        )
        assert active_title in output
        assert "特藏正文" in output
        assert "https://www.wikidata.org/wiki/Q123" in output
        assert "未找到该特藏条目" in archived
    finally:
        _cleanup_special(active_title)
        _cleanup_special(archived_title)


def test_get_scholar_profile_reads_papers_and_venues():
    """学人档案工具读取论文与期刊出处"""
    from app.tools.special_collection import get_scholar_profile

    title = "探针学人"
    item_id = _insert_scholar(title=title)
    try:
        output = asyncio.run(get_scholar_profile.ainvoke({"scholar_item_id": item_id}))
        assert title in output
        assert "论文数量：2" in output
        assert "题名一" in output
        assert "Plos One" in output
        assert "2011" in output
    finally:
        _cleanup_special(title)


def test_get_special_exhibition_detail_reads_published_exhibition():
    """展览详情工具只读已发布展览"""
    from app.tools.special_collection import get_special_exhibition_detail

    published_title = "探针展览详情"
    draft_title = "探针草稿展览详情"
    published_id = _insert_exhibition(title=published_title, status="published")
    draft_id = _insert_exhibition(title=draft_title, status="draft")
    try:
        output = asyncio.run(
            get_special_exhibition_detail.ainvoke({"exhibition_id": published_id})
        )
        draft = asyncio.run(
            get_special_exhibition_detail.ainvoke({"exhibition_id": draft_id})
        )
        assert published_title in output
        assert "展览叙事" in output
        assert "展项" in output
        assert "未找到该展览" in draft
    finally:
        _cleanup_exhibition(published_title)
        _cleanup_exhibition(draft_title)


def test_list_special_exhibitions_only_returns_published():
    """展览列表工具只返回已发布展览"""
    from app.tools.special_collection import list_special_exhibitions

    published_title = "探针已发布展览"
    draft_title = "探针草稿展览"
    _insert_exhibition(title=published_title, status="published")
    _insert_exhibition(title=draft_title, status="draft")
    try:
        output = asyncio.run(list_special_exhibitions.ainvoke({"limit": 10}))
        assert published_title in output
        assert draft_title not in output
        assert "展项 1 个" in output
    finally:
        _cleanup_exhibition(published_title)
        _cleanup_exhibition(draft_title)

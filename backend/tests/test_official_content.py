"""官网内容接入的解析、环境开关与端点守卫"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date

from app.schemas.knowledge import normalize_knowledge_source
from app.services.official_content_service import (
    normalize_title,
    parse_article_text,
    parse_list_items,
    parse_page_count,
)


SAMPLE_LIST = """
<ul class="NUDT-list05">
  <li>
    <div class="item-txt06"><h3><a href="/2026/1020/c7592a173451/page.htm">活动报名丨午间治愈手作</a></h3></div>
    <div class="item-date06">2026-10-20</div>
  </li>
  <li>
    <div class="item-txt06"><h3><a href="https://mp.weixin.qq.com/s/abc">外链文章</a></h3></div>
    <div class="item-date06">2026-10-18</div>
  </li>
</ul>
<span>页码 1 / 3</span>
"""


SAMPLE_ARTICLE = """
<div class="wp_articlecontent">
  <p>活动时间：10月26日 12:30-14:00</p>
  <table><tr><th>读者类型</th><th>借书总量</th></tr><tr><td>本科生</td><td>10</td></tr></table>
</div>
"""


def test_parse_list_items_and_pagination():
    """解析官网列表页条目并提取总页数"""
    items = parse_list_items(SAMPLE_LIST, "https://library.xujc.com/xszl/list.htm")
    assert len(items) == 2
    assert items[0]["title"] == "活动报名丨午间治愈手作"
    assert items[0]["published_at"] == date(2026, 10, 20)
    assert items[0]["source_url"].startswith("https://library.xujc.com/2026/")
    assert parse_page_count(SAMPLE_LIST) == 3


def test_parse_article_preserves_table_rows():
    """解析文章正文时保留表格行文本"""
    text = parse_article_text(SAMPLE_ARTICLE)
    assert "活动时间" in text
    assert "读者类型 | 借书总量" in text
    assert "本科生 | 10" in text


def test_title_normalization_only_affects_dedup():
    """标题归一化仅用于去重，去掉前缀并统一小写"""
    assert normalize_title("活动报名丨周末阅读") == normalize_title("周末阅读")
    assert normalize_title("A B") == "ab"


def test_official_source_is_allowed():
    """知识库来源接受图书馆官网并把旧英文代码归一化为中文值"""
    assert normalize_knowledge_source("图书馆官网") == "图书馆官网"
    assert normalize_knowledge_source("library_official") == "图书馆官网"


def test_off_mode_disables_online_capabilities():
    """校验 off 模式强制关闭全部在线数据能力"""
    from app import config

    assert config.ONLINE_DATA_MODE == "off"
    assert config.ONLINE_DATA_ENABLED is False
    assert config.BOOK_DATA_SOURCE == "db"
    assert config.SEARCH_PROVIDER == "none"
    assert config.DEEPSEEK_FETCH_ENABLED is False
    assert config.WECHAT_SYNC_PROVIDER == "none"
    assert config.CATALOG_HIGHLIGHTS_SYNC_ENABLED is False
    assert config.LATEST_NEWS_SYNC_ENABLED is False
    assert config.OFFICIAL_CONTENT_SYNC_ENABLED is False


def test_off_mode_overrides_online_settings():
    """校验子进程中 off 模式覆盖显式开启的在线设置"""
    env = os.environ.copy()
    env.update(
        {
            "ONLINE_DATA_MODE": "off",
            "BOOK_DATA_SOURCE": "online",
            "SEARCH_PROVIDER": "deepseek",
            "DEEPSEEK_FETCH_ENABLED": "1",
            "WECHAT_SYNC_PROVIDER": "api",
            "CATALOG_HIGHLIGHTS_SYNC_ENABLED": "1",
            "LATEST_NEWS_SYNC_ENABLED": "1",
            "OFFICIAL_CONTENT_SYNC_ENABLED": "1",
        }
    )
    code = (
        "from app import config; "
        "print(config.ONLINE_DATA_MODE, config.BOOK_DATA_SOURCE, config.SEARCH_PROVIDER, "
        "config.DEEPSEEK_FETCH_ENABLED, config.WECHAT_SYNC_PROVIDER, "
        "config.CATALOG_HIGHLIGHTS_SYNC_ENABLED, config.LATEST_NEWS_SYNC_ENABLED, "
        "config.OFFICIAL_CONTENT_SYNC_ENABLED)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "off db none False none False False False"


def test_on_mode_enables_online_capabilities():
    """校验子进程中 on 模式按环境变量启用在线能力"""
    env = os.environ.copy()
    env.update(
        {
            "ONLINE_DATA_MODE": "on",
            "BOOK_DATA_SOURCE": "online",
            "LATEST_NEWS_SYNC_ENABLED": "1",
            "CATALOG_HIGHLIGHTS_SYNC_ENABLED": "1",
            "OFFICIAL_CONTENT_SYNC_ENABLED": "1",
            "SEARCH_PROVIDER": "deepseek",
            "DEEPSEEK_FETCH_ENABLED": "1",
            "WECHAT_SYNC_PROVIDER": "api",
        }
    )
    code = (
        "from app import config; "
        "print(config.ONLINE_DATA_MODE, config.BOOK_DATA_SOURCE, "
        "config.OFFICIAL_CONTENT_SYNC_ENABLED, config.SEARCH_PROVIDER, "
        "config.DEEPSEEK_FETCH_ENABLED, config.WECHAT_SYNC_PROVIDER, "
        "config.CATALOG_HIGHLIGHTS_SYNC_ENABLED, config.LATEST_NEWS_SYNC_ENABLED)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "on online True deepseek True api True True"


async def test_reading_api_is_disabled_locally(client):
    """校验本地模式阅读活动端点返回未启用与空列表"""
    response = client.get("/api/v1/reading-activities")
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert body["items"] == []


async def test_reading_api_filters_and_paginates(client, monkeypatch):
    """校验启用后阅读活动端点按专题与关键词过滤"""
    from app.database.models import ReadingArticle
    from app.database.session import async_session
    from app.routers import reading as reading_router

    async with async_session() as session:
        session.add_all(
            [
                ReadingArticle(
                    project_key="AIxlzt",
                    project_label="AI系列专题",
                    title="AI 训练营",
                    summary="面向学生的 AI 活动",
                    published_at=date(2026, 10, 20),
                    source_url="https://library.xujc.com/2026/1020/test-a/page.htm",
                    is_external=False,
                ),
                ReadingArticle(
                    project_key="dsh",
                    project_label="读书会",
                    title="读书会活动",
                    summary="阅读分享",
                    published_at=date(2026, 10, 18),
                    source_url="https://mp.weixin.qq.com/s/test-b",
                    is_external=True,
                ),
            ]
        )
        await session.commit()

    monkeypatch.setattr(reading_router, "ONLINE_DATA_ENABLED", True)
    response = client.get("/api/v1/reading-activities", params={"project": "AIxlzt", "q": "AI"})
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["total"] == 1
    assert body["items"][0]["title"] == "AI 训练营"
    assert body["projects"][0]["key"] == "AIxlzt"


async def test_new_knowledge_entry_commits_before_embedding(monkeypatch):
    """校验新建知识条目先提交再在事务外嵌入"""
    from sqlalchemy import delete

    from app.database.models import KnowledgeEntry
    from app.database.session import async_session
    from app.services import official_content_service as ocs

    url = f"{ocs.BASE_URL}/test-guide/list.htm"
    seen: dict = {}

    async def fake_fetch(client, target):
        """fake抓取信息"""
        return "<html>ok</html>"

    def fake_parse(html):
        """fake解析信息"""
        return "正" * 100

    async def fake_index(entry, session):
        """fake索引信息"""
        seen["id"] = entry.id
        seen["in_transaction"] = session.in_transaction()

    monkeypatch.setattr(ocs, "SERVICE_GUIDES", (("测试官网指南", "test-guide", "通用资料"),))
    monkeypatch.setattr(ocs, "_fetch", fake_fetch)
    monkeypatch.setattr(ocs, "parse_article_text", fake_parse)
    monkeypatch.setattr(ocs, "_index_knowledge", fake_index)

    try:
        async with async_session() as session:
            stats = await ocs.sync_service_guides(session, None)
        assert stats["created"] == 1
        assert seen["id"] is not None
        assert seen["in_transaction"] is False, "嵌入开始时仍有未提交的写事务"
    finally:
        async with async_session() as session:
            await session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.source_url == url))
            await session.commit()


async def test_new_regulation_commits_before_embedding(monkeypatch):
    """校验新建规章先提交再在事务外嵌入"""
    from sqlalchemy import delete

    from app.database.models import Regulation
    from app.database.session import async_session
    from app.services import official_content_service as ocs

    url = f"{ocs.BASE_URL}/test-rule/page.htm"
    seen: dict = {}

    async def fake_fetch(client, target):
        """fake抓取信息"""
        return "<html>ok</html>"

    def fake_list(html, base_url):
        """fake列出信息"""
        return [{"title": "测试官网规章", "source_url": url}]

    def fake_parse(html):
        """fake解析信息"""
        return "正" * 100

    async def fake_index(regulation, session):
        """fake索引信息"""
        seen["id"] = regulation.id
        seen["in_transaction"] = session.in_transaction()

    monkeypatch.setattr(ocs, "RULE_COLUMNS", (("test-rule", "测试官网规章", "service"),))
    monkeypatch.setattr(ocs, "RULE_STATIC_PAGES", ())
    monkeypatch.setattr(ocs, "RULE_OTHER_TITLES", ())
    monkeypatch.setattr(ocs, "_fetch", fake_fetch)
    monkeypatch.setattr(ocs, "parse_list_items", fake_list)
    monkeypatch.setattr(ocs, "parse_article_text", fake_parse)
    monkeypatch.setattr(ocs, "_index_regulation", fake_index)

    try:
        async with async_session() as session:
            stats = await ocs.sync_regulations(session, None)
        assert stats["created"] == 1
        assert seen["id"] is not None
        assert seen["in_transaction"] is False, "嵌入开始时仍有未提交的写事务"
    finally:
        async with async_session() as session:
            await session.execute(delete(Regulation).where(Regulation.source_url == url))
            await session.commit()


class TestSyncLoopMonths:
    """校验同步循环传递每轮 months 设置并在缺失时回退默认值"""

    async def test_months_comes_from_setting_with_default_fallback(self, monkeypatch):
        """校验 months 取自同步设置并在无有效值时回退默认值"""
        import asyncio

        import pytest

        from app.database.session import async_session
        from app.services import official_content_service as ocs
        from app.services import sync_admin_service as sas

        monkeypatch.setattr(sas, "DISABLED_POLL_SECONDS", 0.01)
        seen = []

        async def fake_sync_all(session, *, months=ocs.OFFICIAL_CONTENT_MONTHS):
            """fake同步all信息"""
            seen.append(months)
            return {
                "guides": {"created": 0, "updated": 0, "skipped": 0, "failed": 0},
                "regulations": {"created": 0, "updated": 0, "skipped": 0, "failed": 0},
                "reading": {"created": 0, "updated": 0, "skipped": 0, "failed": 0},
            }

        monkeypatch.setattr(ocs, "sync_all", fake_sync_all)

        rounds = [
            {"enabled": True, "interval_hours": 0.00001, "months": 7},
            # 配置里没有有效 months 时回退环境默认值
            {"enabled": True, "interval_hours": 0.00001, "months": None},
        ]

        async def fake_get_loop_setting(session_factory, task):
            """fake获取loopsetting信息"""
            assert task == "official_content"
            if not rounds:
                # 用 CancelledError 结束循环，与进程关闭时一致
                raise asyncio.CancelledError
            return rounds.pop(0)

        monkeypatch.setattr(sas, "get_loop_setting", fake_get_loop_setting)

        with pytest.raises(asyncio.CancelledError):
            await ocs.sync_loop(async_session)

        assert seen == [7, ocs.OFFICIAL_CONTENT_MONTHS]

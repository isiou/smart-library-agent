"""
官网内容接入的解析、环境开关与 API 守卫
"""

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
    items = parse_list_items(SAMPLE_LIST, "https://library.xujc.com/xszl/list.htm")
    assert len(items) == 2
    assert items[0]["title"] == "活动报名丨午间治愈手作"
    assert items[0]["published_at"] == date(2026, 10, 20)
    assert items[0]["source_url"].startswith("https://library.xujc.com/2026/")
    assert parse_page_count(SAMPLE_LIST) == 3


def test_parse_article_preserves_table_rows():
    text = parse_article_text(SAMPLE_ARTICLE)
    assert "活动时间" in text
    assert "读者类型 | 借书总量" in text
    assert "本科生 | 10" in text


def test_title_normalization_only_affects_dedup():
    assert normalize_title("活动报名丨周末阅读") == normalize_title("周末阅读")
    assert normalize_title("A B") == "ab"


def test_official_source_is_allowed():
    assert normalize_knowledge_source("图书馆官网") == "图书馆官网"
    assert normalize_knowledge_source("library_official") == "图书馆官网"


def test_off_mode_disables_online_capabilities():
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
    response = client.get("/api/v1/reading-activities")
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert body["items"] == []


async def test_reading_api_filters_and_paginates(client, monkeypatch):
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

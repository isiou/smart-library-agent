"""馆藏检索：FTS5、2 字兜底与历史预算"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.database.models import Book
from app.database.session import async_session
from app.services import book_search_service as bss
from app.services.agent_service import _trim_history


async def _pick_title(min_length: int) -> str | None:
    """挑一个不小于指定长度的图书书名"""
    async with async_session() as session:
        return (
            await session.execute(
                select(Book.title)
                .where(Book.title.is_not(None), func.length(Book.title) >= min_length)
                .order_by(Book.id)
                .limit(1)
            )
        ).scalar()


async def _set_fts_ready(ready: bool) -> None:
    """设置 FTS 索引的就绪状态"""
    from sqlalchemy import text

    async with async_session() as session:
        await session.execute(
            text(
                "UPDATE search_index_state SET ready = :ready WHERE name = 'books_fts'"
            ),
            {"ready": 1 if ready else 0},
        )
        await session.commit()


async def test_fts_search_matches_title(client):
    """FTS 路径按书名命中"""
    title = await _pick_title(3)
    if not title:
        return
    assert bss.rebuild_fts_index(force=True) is True
    response = client.get(
        "/api/v1/books/search", params={"q": title[: max(3, len(title))]}
    )
    assert response.status_code == 200, response.text
    assert any(item["title"] == title for item in response.json()["items"])


async def test_short_query_uses_scan_fallback(client):
    """2 字查询走扫描兜底并返回结果"""
    title = await _pick_title(2)
    if not title:
        return
    await _set_fts_ready(False)
    response = client.get("/api/v1/books/search", params={"q": title[:2]})
    assert response.status_code == 200, response.text
    assert response.json()["items"]


async def test_trigger_indexes_new_book(client):
    """新写入的图书由触发器自动索引并可检索"""
    assert bss.rebuild_fts_index(force=True) is True
    unique = f"FTS触发测试{uuid.uuid4().hex[:8]}"
    async with async_session() as session:
        session.add(Book(title=unique, author="测试", status="available"))
        await session.commit()
    response = client.get("/api/v1/books/search", params={"q": unique})
    assert response.status_code == 200, response.text
    assert any(item["title"] == unique for item in response.json()["items"])


async def test_fts_disabled_falls_back(client, monkeypatch):
    """FTS 关闭时退回扫描且不报错"""
    title = await _pick_title(3)
    if not title:
        return
    monkeypatch.setattr(bss, "BOOK_SEARCH_FTS_ENABLED", False)
    response = client.get("/api/v1/books/search", params={"q": title})
    assert response.status_code == 200, response.text
    assert response.json()["items"]


def test_history_budget_keeps_recent_messages():
    """历史裁剪不超预算并保留最近消息"""
    messages = [{"role": "user", "content": "x" * 1000} for _ in range(10)]
    trimmed = _trim_history(messages, limit=2500)
    assert sum(len(item["content"]) for item in trimmed) <= 2500
    assert trimmed[-1] is messages[-1]


def test_history_budget_keeps_oversized_last_message():
    """超长的最后一条消息单独保留"""
    messages = [
        {"role": "user", "content": "x" * 1000},
        {"role": "assistant", "content": "y" * 5000},
    ]
    trimmed = _trim_history(messages, limit=2500)
    assert trimmed == [messages[-1]]


async def test_multi_keyword_search_splits_terms(client):
    """`三体 黑暗森林` 必须按两个词 AND 命中《三体II：黑暗森林》"""
    response = client.get(
        "/api/v1/books/search", params={"q": "三体 黑暗森林", "size": 20}
    )
    assert response.status_code == 200, response.text
    titles = [item["title"] for item in response.json()["items"]]
    assert "三体II：黑暗森林" in titles


async def test_multi_keyword_two_char_terms_with_author_and_category(client):
    """两个 2 字词也要走扫描 AND，并与 author/category 过滤组合"""
    response = client.get(
        "/api/v1/books/search",
        params={
            "q": "三体 黑暗",
            "author": "刘慈欣",
            "category": "fiction",
            "size": 20,
        },
    )
    assert response.status_code == 200, response.text
    titles = [item["title"] for item in response.json()["items"]]
    assert "三体II：黑暗森林" in titles


def test_query_length_is_bounded(client):
    """超长查询在入口被 422 拒绝，不应构造数千个 LIKE 条件"""
    response = client.get("/api/v1/books/search", params={"q": " ".join(["词"] * 1000)})
    assert response.status_code == 422


def test_query_terms_are_capped():
    """服务层同样兜底：即使绕过 HTTP 入口，也最多保留 8 个词"""
    terms = bss._query_terms(" ".join(f"term{index}" for index in range(1000)))
    assert len(terms) == bss._MAX_QUERY_TERMS


async def test_same_title_pagination_is_stable_in_both_paths(client):
    """FTS 与 2 字扫描路径都必须用 title, id 排序，翻页不重复、不遗漏"""
    from sqlalchemy import delete

    from app.database.models import Book
    from app.database.session import async_session

    cases = (("同名排序测试", "同名排序测试"), ("龘靐", "龘靐"))
    try:
        async with async_session() as session:
            for title, _query in cases:
                session.add_all(
                    [
                        Book(title=title, author=f"作者甲{title}", status="available"),
                        Book(title=title, author=f"作者乙{title}", status="available"),
                    ]
                )
            await session.commit()
        assert bss.rebuild_fts_index(force=True) is True

        for _title, query in cases:
            seen: list[int] = []
            for page in (1, 2):
                response = client.get(
                    "/api/v1/books/search",
                    params={"q": query, "page": page, "size": 1},
                )
                assert response.status_code == 200, response.text
                items = response.json()["items"]
                assert len(items) == 1
                seen.append(items[0]["id"])
            assert len(set(seen)) == 2, f"{query} 的两页返回了同一本书：{seen}"
    finally:
        async with async_session() as session:
            for title, _query in cases:
                await session.execute(delete(Book).where(Book.title == title))
            await session.commit()

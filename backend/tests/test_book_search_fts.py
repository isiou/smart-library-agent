"""
馆藏检索：FTS5、2 字兜底与历史预算
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.database.models import Book
from app.database.session import async_session
from app.services import book_search_service as bss
from app.services.agent_service import _trim_history


async def _pick_title(min_length: int) -> str | None:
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
    from sqlalchemy import text

    async with async_session() as session:
        await session.execute(
            text("UPDATE search_index_state SET ready = :ready WHERE name = 'books_fts'"),
            {"ready": 1 if ready else 0},
        )
        await session.commit()


async def test_fts_search_matches_title(client):
    title = await _pick_title(3)
    if not title:
        return
    assert bss.rebuild_fts_index(force=True) is True
    response = client.get("/api/v1/books/search", params={"q": title[: max(3, len(title))]})
    assert response.status_code == 200, response.text
    assert any(item["title"] == title for item in response.json()["items"])


async def test_short_query_uses_scan_fallback(client):
    title = await _pick_title(2)
    if not title:
        return
    await _set_fts_ready(False)
    response = client.get("/api/v1/books/search", params={"q": title[:2]})
    assert response.status_code == 200, response.text
    assert response.json()["items"]


async def test_trigger_indexes_new_book(client):
    assert bss.rebuild_fts_index(force=True) is True
    unique = f"FTS触发测试{uuid.uuid4().hex[:8]}"
    async with async_session() as session:
        session.add(Book(title=unique, author="测试", status="available"))
        await session.commit()
    response = client.get("/api/v1/books/search", params={"q": unique})
    assert response.status_code == 200, response.text
    assert any(item["title"] == unique for item in response.json()["items"])


async def test_fts_disabled_falls_back(client, monkeypatch):
    title = await _pick_title(3)
    if not title:
        return
    monkeypatch.setattr(bss, "BOOK_SEARCH_FTS_ENABLED", False)
    response = client.get("/api/v1/books/search", params={"q": title})
    assert response.status_code == 200, response.text
    assert response.json()["items"]


def test_history_budget_keeps_recent_messages():
    messages = [{"role": "user", "content": "x" * 1000} for _ in range(10)]
    trimmed = _trim_history(messages, limit=2500)
    assert sum(len(item["content"]) for item in trimmed) <= 2500
    assert trimmed[-1] is messages[-1]


def test_history_budget_keeps_oversized_last_message():
    messages = [{"role": "user", "content": "x" * 1000}, {"role": "assistant", "content": "y" * 5000}]
    trimmed = _trim_history(messages, limit=2500)
    assert trimmed == [messages[-1]]

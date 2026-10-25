"""知识库分类归一化与总览端点的守卫。

分类是前端筛选、编辑表单与 PDF 上传共用的固定集合；历史数据里出现过 `feq`
这类拼写，写入时必须归一化，读取筛选时必须同时匹配别名。总览端点用于管理页
顶部的条目/索引统计，且只对管理员开放。
"""

from __future__ import annotations

import asyncio
import sys
import uuid

import pytest
from pydantic import ValidationError

from app.schemas.knowledge import (
    KnowledgeEntryCreate,
    KnowledgeEntryUpdate,
    normalize_knowledge_category,
)


def test_legacy_feq_normalizes_to_faq():
    assert normalize_knowledge_category("feq") == "常见问题"
    assert normalize_knowledge_category(" FAQ ") == "常见问题"
    assert normalize_knowledge_category("faq") == "常见问题"


def test_unknown_category_is_rejected():
    with pytest.raises(ValueError):
        normalize_knowledge_category("bogus")


def test_create_and_update_normalize_category_and_source():
    created = KnowledgeEntryCreate(title="t", content="c", category="feq", source="manual")
    assert created.category == "常见问题"
    assert created.source == "手动录入"
    updated = KnowledgeEntryUpdate(category="FEQ")
    assert updated.category == "常见问题"
    with pytest.raises(ValidationError):
        KnowledgeEntryCreate(title="t", content="c", category="bogus")


def test_blank_title_is_rejected():
    with pytest.raises(ValidationError):
        KnowledgeEntryCreate(title="   ", content="c")


def _insert_legacy_entry(category: str, title: str) -> int:
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async def run() -> int:
        async with async_session() as session:
            entry = KnowledgeEntry(
                title=title,
                content="历史分类测试正文",
                category=category,
                source="manual",
                is_vectorized=False,
            )
            session.add(entry)
            await session.commit()
            await session.refresh(entry)
            return entry.id

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return asyncio.run(run(), **kwargs)


def _delete_entry(entry_id: int) -> None:
    from sqlalchemy import delete

    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async def run() -> None:
        async with async_session() as session:
            await session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            await session.commit()

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    asyncio.run(run(), **kwargs)


def test_filter_by_faq_includes_legacy_feq(client, admin):
    marker = f"历史分类测试{uuid.uuid4().hex[:8]}"
    entry_id = _insert_legacy_entry("feq", marker)
    try:
        response = client.get(
            "/api/v1/knowledge",
            params={"category": "常见问题", "q": marker, "size": 10},
            headers=admin,
        )
        assert response.status_code == 200
        items = response.json()["items"]
        assert [item["id"] for item in items] == [entry_id]
        assert items[0]["category"] == "feq"
    finally:
        _delete_entry(entry_id)


def test_stats_requires_admin(client, student):
    response = client.get("/api/v1/knowledge/stats", headers=student)
    assert response.status_code == 403


def test_stats_returns_consistent_totals(client, admin):
    response = client.get("/api/v1/knowledge/stats", headers=admin)
    assert response.status_code == 200, response.text
    data = response.json()
    assert {"total", "indexed", "unindexed", "categories"} <= data.keys()
    assert data["indexed"] + data["unindexed"] == data["total"]
    assert data["categories"] >= 0

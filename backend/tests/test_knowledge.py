"""
知识库分类归一化与总览端点的守卫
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


async def test_recover_stale_processing_pdf_entries():
    """重启后遗留的 processing 行必须变成 failed，并带上可读原因。"""
    from sqlalchemy import delete

    from app.database.models import KnowledgeEntry
    from app.database.session import async_session
    from app.routers.knowledge import recover_stale_pdf_entries

    async with async_session() as session:
        entry = KnowledgeEntry(
            title="僵尸 PDF 测试",
            content="",
            category="通用资料",
            source="PDF 文档导入",
            status="processing",
        )
        session.add(entry)
        await session.commit()
        entry_id = entry.id

    try:
        recovered = await recover_stale_pdf_entries()
        assert recovered >= 1
        async with async_session() as session:
            row = await session.get(KnowledgeEntry, entry_id)
            assert row.status == "failed"
            assert row.content
    finally:
        async with async_session() as session:
            await session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            await session.commit()


def test_pdf_page_limit_is_rejected_before_processing(client, admin, monkeypatch):
    """超过页数上限的上传必须在创建占位行之前返回 413，且不留下文件。"""
    from pathlib import Path

    from app import config
    from app.routers import knowledge as knowledge_router
    from app.services.attachment_service import MAX_PDF_PAGES

    monkeypatch.setattr(
        knowledge_router.DocumentService,
        "pdf_page_count",
        staticmethod(lambda path: MAX_PDF_PAGES + 1),
    )
    upload_dir = Path(config.UPLOAD_DIR)
    before = set(upload_dir.iterdir()) if upload_dir.exists() else set()

    response = client.post(
        "/api/v1/knowledge/upload-pdf",
        files={"file": ("big.pdf", b"%PDF-1.4\nfake", "application/pdf")},
        data={"refine": "false"},
        headers=admin,
    )

    assert response.status_code == 413
    after = set(upload_dir.iterdir()) if upload_dir.exists() else set()
    assert after == before

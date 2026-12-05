"""知识库分类归一化与总览端点的守卫"""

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
    """测试legacyfeqnormalizesfaq信息"""
    assert normalize_knowledge_category("feq") == "常见问题"
    assert normalize_knowledge_category(" FAQ ") == "常见问题"
    assert normalize_knowledge_category("faq") == "常见问题"


def test_unknown_category_is_rejected():
    """测试未知分类判断rejected信息"""
    with pytest.raises(ValueError):
        normalize_knowledge_category("bogus")


def test_create_and_update_normalize_category_and_source():
    """测试创建更新归一化分类来源信息"""
    created = KnowledgeEntryCreate(title="t", content="c", category="feq", source="manual")
    assert created.category == "常见问题"
    assert created.source == "手动录入"
    updated = KnowledgeEntryUpdate(category="FEQ")
    assert updated.category == "常见问题"
    with pytest.raises(ValidationError):
        KnowledgeEntryCreate(title="t", content="c", category="bogus")


def test_blank_title_is_rejected():
    """测试空白标题判断rejected信息"""
    with pytest.raises(ValidationError):
        KnowledgeEntryCreate(title="   ", content="c")


def _insert_legacy_entry(category: str, title: str) -> int:
    """插入legacy条目信息

    Args:
        category: 文本结果
        title: 文本结果

    Returns:
        整数结果
    """
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async def run() -> int:
        """运行信息

        Returns:
            整数结果
        """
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
    """删除条目信息

    Args:
        entry_id: 整数结果
    """
    from sqlalchemy import delete

    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async def run() -> None:
        """运行信息"""
        async with async_session() as session:
            await session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
            await session.commit()

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    asyncio.run(run(), **kwargs)


def test_filter_by_faq_includes_legacy_feq(client, admin):
    """测试过滤faq包含legacyfeq信息

    Args:
        client: 客户端参数
        admin: 管理员参数
    """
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
    """测试统计requires管理员信息"""
    response = client.get("/api/v1/knowledge/stats", headers=student)
    assert response.status_code == 403


def test_stats_returns_consistent_totals(client, admin):
    """测试统计返回consistenttotals信息"""
    response = client.get("/api/v1/knowledge/stats", headers=admin)
    assert response.status_code == 200, response.text
    data = response.json()
    assert {"total", "indexed", "unindexed", "categories"} <= data.keys()
    assert data["indexed"] + data["unindexed"] == data["total"]
    assert data["categories"] >= 0


async def test_recover_stale_processing_pdf_entries():
    """重启后遗留的 processing 行必须变成 failed，并带上可读原因"""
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
    """超过页数上限的上传必须在创建占位行之前返回 413，且不留下文件"""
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


def _fail_vectorize(entry, *, upgrade: bool = False):
    """failvectorize信息"""
    raise ConnectionError("模拟嵌入服务不可用")


def _ok_vectorize(entry, *, upgrade: bool = False):
    """okvectorize信息"""
    return 1, 1


def _create_entry_via_api(client, admin: dict, marker: str) -> dict:
    """创建条目viaAPI信息

    Args:
        client: 客户端参数
        admin: 字典结果
        marker: 文本结果

    Returns:
        字典结果
    """
    response = client.post(
        "/api/v1/knowledge",
        json={
            "title": marker,
            "content": "契约测试正文",
            "category": "通用资料",
            "source": "手动录入",
        },
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestVectorizationContract:
    """向量化失败的 HTTP 契约：内容写入成功 = 2xx + is_vectorized=false + index_warning"""

    def test_list_returns_pagination_envelope_with_size(self, client, admin):
        """测试列出返回paginationenvelopesize信息"""
        response = client.get("/api/v1/knowledge", params={"size": 5}, headers=admin)
        assert response.status_code == 200, response.text
        body = response.json()
        assert {"items", "total", "page", "size"} <= body.keys()
        assert body["size"] == 5

    def test_create_index_failure_returns_201_with_warning(self, client, admin, monkeypatch):
        """测试创建索引失败返回201warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _fail_vectorize)
        created = _create_entry_via_api(client, admin, f"索引失败契约{uuid.uuid4().hex[:8]}")
        try:
            assert created["is_vectorized"] is False
            assert created["index_warning"]
            # 异常细节（类型名/消息）不得进响应体
            assert "connectionerror" not in created["index_warning"].lower()
        finally:
            _delete_entry(created["id"])

    def test_create_index_success_has_no_warning(self, client, admin, monkeypatch):
        """测试创建索引success判断warning信息"""
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _ok_vectorize)
        created = _create_entry_via_api(client, admin, f"索引成功契约{uuid.uuid4().hex[:8]}")
        try:
            assert created["is_vectorized"] is True
            assert created["index_warning"] is None
        finally:
            _delete_entry(created["id"])

    def test_update_index_failure_returns_200_with_warning(self, client, admin, monkeypatch):
        """测试更新索引失败返回200warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _ok_vectorize)
        created = _create_entry_via_api(client, admin, f"更新索引失败{uuid.uuid4().hex[:8]}")
        entry_id = created["id"]
        try:
            monkeypatch.setattr(knowledge_router, "_vectorize_entry", _fail_vectorize)
            response = client.put(
                f"/api/v1/knowledge/{entry_id}",
                json={"content": "更新后的正文"},
                headers=admin,
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["is_vectorized"] is False
            assert body["index_warning"]
            assert "connectionerror" not in body["index_warning"].lower()
        finally:
            _delete_entry(entry_id)

    def test_wechat_import_index_failure_returns_200_with_warning(self, client, admin, monkeypatch):
        """测试wechat导入索引失败返回200warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _fail_vectorize)
        response = client.post(
            "/api/v1/knowledge/import-wechat",
            json={
                "title": f"导入索引失败{uuid.uuid4().hex[:8]}",
                "content": "公众号正文",
            },
            headers=admin,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["is_vectorized"] is False
        assert body["index_warning"]
        _delete_entry(body["id"])

    def test_reindex_embedding_failure_returns_503(self, client, admin, monkeypatch):
        """测试reindex嵌入失败返回503信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _ok_vectorize)
        created = _create_entry_via_api(client, admin, f"重建失败契约{uuid.uuid4().hex[:8]}")
        entry_id = created["id"]
        try:
            monkeypatch.setattr(knowledge_router, "_vectorize_entry", _fail_vectorize)
            response = client.post(f"/api/v1/knowledge/{entry_id}/reindex", headers=admin)
            assert response.status_code == 503, response.text
            assert response.json()["detail"] == "重建语义索引失败，请稍后重试。"
        finally:
            _delete_entry(entry_id)


class TestKnowledgeAudit:
    def test_write_operations_are_audited(self, client, admin, monkeypatch, caplog):
        """测试写入operations判断audited信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
            caplog: 参数值
        """
        import logging

        from app.routers import knowledge as knowledge_router

        caplog.set_level(logging.INFO, logger="app.audit")
        monkeypatch.setattr(knowledge_router, "_vectorize_entry", _ok_vectorize)
        created = _create_entry_via_api(client, admin, f"审计契约{uuid.uuid4().hex[:8]}")
        entry_id = created["id"]
        try:
            updated = client.put(
                f"/api/v1/knowledge/{entry_id}",
                json={"content": "更新后的正文"},
                headers=admin,
            )
            assert updated.status_code == 200, updated.text
        finally:
            deleted = client.delete(f"/api/v1/knowledge/{entry_id}", headers=admin)
            assert deleted.status_code == 200, deleted.text

        messages = [record.getMessage() for record in caplog.records]
        for action in ("knowledge_create", "knowledge_update", "knowledge_delete"):
            assert any(
                f"action={action}" in message and f"target={entry_id}" in message for message in messages
            ), messages


class TestKnowledgeVisibilityContract:
    """知识库可见性：仅管理员可直接查看，游客与普通用户经助手检索获取"""

    def test_detail_and_list_admin_only(self, client, admin, student):
        """测试详情列出管理员信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            student: 学生参数
        """
        created = _create_entry_via_api(client, admin, f"可见性契约{uuid.uuid4().hex[:8]}")
        # 匿名 → 401（未登录）
        assert client.get(f"/api/v1/knowledge/{created['id']}").status_code == 401
        assert client.get("/api/v1/knowledge").status_code == 401
        # 普通登录用户 → 403（禁止，而不是被误当成"登录过期"踢下线）
        assert client.get(f"/api/v1/knowledge/{created['id']}", headers=student).status_code == 403
        assert client.get("/api/v1/knowledge", headers=student).status_code == 403
        # 管理员 → 200
        detail = client.get(f"/api/v1/knowledge/{created['id']}", headers=admin)
        assert detail.status_code == 200, detail.text
        assert detail.json()["title"].startswith("可见性契约")
        listing = client.get("/api/v1/knowledge", headers=admin)
        assert listing.status_code == 200, listing.text

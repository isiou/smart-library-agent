"""规章制度写路径的向量化契约与审计守卫"""

from __future__ import annotations

import logging
import uuid

from app.routers import regulations as regulations_router


def _ok_vectorize(**kwargs) -> int:
    """okvectorize信息"""
    return 1


def _fail_vectorize(**kwargs) -> int:
    """failvectorize信息"""
    raise ConnectionError("模拟嵌入服务不可用")


def _create_regulation(client, admin: dict, marker: str) -> dict:
    """创建regulation信息"""
    response = client.post(
        "/api/v1/regulations",
        json={"title": marker, "content": "契约测试内容", "category": "service"},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _delete_regulation(client, admin: dict, regulation_id: int) -> None:
    """删除regulation信息"""
    client.delete(f"/api/v1/regulations/{regulation_id}", headers=admin)


class TestVectorizationContract:
    """向量化失败契约与知识库同口径：内容写入成功 = 2xx + false + index_warning"""

    def test_create_index_success_has_no_warning(self, client, admin, monkeypatch):
        """测试创建索引success判断warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        monkeypatch.setattr(
            regulations_router.RAGService,
            "replace_entry_vectors",
            staticmethod(_ok_vectorize),
        )
        created = _create_regulation(client, admin, f"索引成功契约{uuid.uuid4().hex[:8]}")
        try:
            assert created["is_vectorized"] is True
            assert created["index_warning"] is None
        finally:
            _delete_regulation(client, admin, created["id"])

    def test_create_index_failure_returns_201_with_warning(self, client, admin, monkeypatch):
        """测试创建索引失败返回201warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        monkeypatch.setattr(
            regulations_router.RAGService,
            "replace_entry_vectors",
            staticmethod(_fail_vectorize),
        )
        created = _create_regulation(client, admin, f"索引失败契约{uuid.uuid4().hex[:8]}")
        try:
            assert created["is_vectorized"] is False
            assert created["index_warning"]
            assert "connectionerror" not in created["index_warning"].lower()
        finally:
            _delete_regulation(client, admin, created["id"])

    def test_update_index_failure_returns_200_with_warning(self, client, admin, monkeypatch):
        """测试更新索引失败返回200warning信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        monkeypatch.setattr(
            regulations_router.RAGService,
            "replace_entry_vectors",
            staticmethod(_ok_vectorize),
        )
        created = _create_regulation(client, admin, f"更新索引失败{uuid.uuid4().hex[:8]}")
        regulation_id = created["id"]
        try:
            monkeypatch.setattr(
                regulations_router.RAGService,
                "replace_entry_vectors",
                staticmethod(_fail_vectorize),
            )
            response = client.put(
                f"/api/v1/regulations/{regulation_id}",
                json={"content": "更新后的内容"},
                headers=admin,
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["is_vectorized"] is False
            assert body["index_warning"]
            assert "connectionerror" not in body["index_warning"].lower()
        finally:
            _delete_regulation(client, admin, regulation_id)

    def test_reindex_embedding_failure_returns_503(self, client, admin, monkeypatch):
        """测试reindex嵌入失败返回503信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
        """
        monkeypatch.setattr(
            regulations_router.RAGService,
            "replace_entry_vectors",
            staticmethod(_ok_vectorize),
        )
        created = _create_regulation(client, admin, f"重建失败契约{uuid.uuid4().hex[:8]}")
        regulation_id = created["id"]
        try:
            monkeypatch.setattr(
                regulations_router.RAGService,
                "replace_entry_vectors",
                staticmethod(_fail_vectorize),
            )
            response = client.post(f"/api/v1/regulations/{regulation_id}/reindex", headers=admin)
            assert response.status_code == 503, response.text
            assert response.json()["detail"] == "重建索引失败，请稍后重试。原有索引未被破坏。"
        finally:
            _delete_regulation(client, admin, regulation_id)


class TestRegulationAudit:
    def test_write_operations_are_audited(self, client, admin, monkeypatch, caplog):
        """测试写入operations判断audited信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
            caplog: 参数值
        """
        caplog.set_level(logging.INFO, logger="app.audit")
        monkeypatch.setattr(
            regulations_router.RAGService,
            "replace_entry_vectors",
            staticmethod(_ok_vectorize),
        )
        created = _create_regulation(client, admin, f"审计契约{uuid.uuid4().hex[:8]}")
        regulation_id = created["id"]
        try:
            updated = client.put(
                f"/api/v1/regulations/{regulation_id}",
                json={"content": "更新后的内容"},
                headers=admin,
            )
            assert updated.status_code == 200, updated.text
        finally:
            deleted = client.delete(f"/api/v1/regulations/{regulation_id}", headers=admin)
            assert deleted.status_code == 200, deleted.text

        messages = [record.getMessage() for record in caplog.records]
        for action in ("regulation_create", "regulation_update", "regulation_delete"):
            assert any(
                f"action={action}" in message and f"target={regulation_id}" in message for message in messages
            ), messages

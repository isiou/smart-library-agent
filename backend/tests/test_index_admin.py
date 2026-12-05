"""索引管理端点：管理员权限、状态结构与清理契约"""

from __future__ import annotations


def _headers(client, user: str) -> dict:
    """请求头信息"""
    response = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_index_status_is_admin_only_and_lists_all_collections(client):
    """测试索引状态判断管理员listsallcollections信息

    Args:
        client: 客户端参数
    """
    admin = _headers(client, "admin")
    response = client.get("/api/v1/admin/indexes/status", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert {item["key"] for item in body["collections"]} == {
        "knowledge_entries",
        "regulations",
        "special_collections",
    }
    assert body["summary"]["total"] >= body["summary"]["indexed"] >= 0
    assert "generated_at" in body

    student = _headers(client, "student1")
    denied = client.get("/api/v1/admin/indexes/status", headers=student)
    assert denied.status_code == 403


def test_rebuild_all_requires_confirmation_marker(client):
    """测试rebuildallrequiresconfirmationmarker信息"""
    admin = _headers(client, "admin")
    response = client.post(
        "/api/v1/admin/indexes/rebuild-all",
        json={"include_special": False, "confirm": "wrong"},
        headers=admin,
    )
    assert response.status_code == 422


def test_rebuild_unknown_collection_is_rejected(client):
    """测试rebuild未知馆藏判断rejected信息"""
    admin = _headers(client, "admin")
    response = client.post("/api/v1/admin/indexes/not_a_collection/rebuild", headers=admin)
    assert response.status_code == 422


def test_clean_orphans_reports_each_collection(client):
    """测试清理orphans报告each馆藏信息"""
    admin = _headers(client, "admin")
    response = client.post("/api/v1/admin/indexes/clean-orphans", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] >= 0
    assert {item["key"] for item in body["collections"]} == {
        "knowledge_entries",
        "regulations",
        "special_collections",
    }


def test_unknown_job_returns_404(client):
    """测试未知job返回404信息"""
    admin = _headers(client, "admin")
    response = client.get("/api/v1/admin/indexes/jobs/not-a-job", headers=admin)
    assert response.status_code == 404

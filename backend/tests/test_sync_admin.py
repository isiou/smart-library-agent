"""
同步管理端：配置落库、仪表盘结构与离线/权限守卫
"""

from __future__ import annotations

import sqlite3

import pytest

from app.config import sqlite_file_path


@pytest.fixture
def clean_sync_rows():
    """
    配置与运行记录是会话级测试库里的持久状态，用例前后都要清掉
    """

    def _clean() -> None:
        con = sqlite3.connect(sqlite_file_path())
        try:
            con.execute("DELETE FROM sync_settings")
            con.execute("DELETE FROM sync_runs")
            con.commit()
        finally:
            con.close()

    _clean()
    yield
    _clean()


def test_dashboard_shape_in_off_mode(client, admin, clean_sync_rows):
    response = client.get("/api/v1/admin/sync", headers=admin)
    assert response.status_code == 200
    body = response.json()
    assert body["online_data_mode"] == "off"
    assert body["online_data_enabled"] is False
    assert {item["key"] for item in body["tasks"]} == {
        "latest_news",
        "catalog_highlights",
        "official_content",
    }
    assert all(item["active"] is False for item in body["tasks"])
    assert all(item["next_run_at"] is None for item in body["tasks"])
    assert body["wechat"]["provider"] == "none"
    assert body["wechat"]["configured"] is False
    for key in (
        "knowledge_official",
        "regulations_official",
        "reading_official",
        "reading_external",
        "latest_news_published",
        "highlights_groups",
    ):
        assert body["content"][key] >= 0


def test_settings_are_saved_to_database(client, admin, clean_sync_rows):
    payload = {
        "tasks": [
            {"task": "latest_news", "enabled": False, "interval_hours": 2.0},
            {
                "task": "catalog_highlights",
                "enabled": True,
                "interval_hours": 6.0,
            },
            {
                "task": "official_content",
                "enabled": True,
                "interval_hours": 24.0,
                "months": 12,
            },
        ]
    }
    response = client.put("/api/v1/admin/sync/settings", headers=admin, json=payload)
    assert response.status_code == 200, response.text
    tasks = {item["key"]: item for item in response.json()["tasks"]}
    assert tasks["latest_news"]["enabled"] is False
    assert tasks["latest_news"]["config_source"] == "database"
    assert tasks["official_content"]["months"] == 12
    assert tasks["official_content"]["active"] is False  # 总开关仍是 off

    fresh = client.get("/api/v1/admin/sync", headers=admin).json()
    fresh_tasks = {item["key"]: item for item in fresh["tasks"]}
    assert fresh_tasks["catalog_highlights"]["interval_hours"] == 6.0
    assert fresh_tasks["catalog_highlights"]["config_source"] == "database"


def test_settings_reject_invalid_payload(client, admin, clean_sync_rows):
    bad_month = {
        "tasks": [
            {
                "task": "official_content",
                "enabled": True,
                "interval_hours": 24.0,
                "months": 0,
            }
        ]
    }
    assert client.put("/api/v1/admin/sync/settings", headers=admin, json=bad_month).status_code == 422

    bad_task = {"tasks": [{"task": "wechat", "enabled": True, "interval_hours": 1.0}]}
    assert client.put("/api/v1/admin/sync/settings", headers=admin, json=bad_task).status_code == 422


def test_trigger_is_blocked_when_online_data_is_off(client, admin, clean_sync_rows):
    response = client.post("/api/v1/admin/sync/official_content/run", headers=admin)
    assert response.status_code == 409
    assert "在线数据模式" in response.json()["detail"]

    unknown = client.post("/api/v1/admin/sync/not-a-task/run", headers=admin)
    assert unknown.status_code == 404


def test_sync_dashboard_requires_admin(client, student):
    assert client.get("/api/v1/admin/sync", headers=student).status_code == 403
    assert client.post("/api/v1/admin/sync/latest_news/run", headers=student).status_code == 403

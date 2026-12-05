"""同步管理端：配置落库、仪表盘结构与离线/权限守卫"""

from __future__ import annotations

import asyncio
import logging
import sqlite3

import pytest
from sqlalchemy import select

from app.config import sqlite_file_path
from app.database.models import LatestNewsSyncRun, SyncRun
from app.database.session import async_session


@pytest.fixture
def clean_sync_rows():
    """配置与运行记录是会话级测试库里的持久状态，用例前后都要清掉"""

    def _clean() -> None:
        """清理信息"""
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
    """测试dashboardshapeoff模式信息

    Args:
        client: 客户端参数
        admin: 管理员参数
        clean_sync_rows: 参数值
    """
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
    """测试settings判断saved数据库信息

    Args:
        client: 客户端参数
        admin: 管理员参数
        clean_sync_rows: 参数值
    """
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
    """测试settingsrejectinvalid载荷信息

    Args:
        client: 客户端参数
        admin: 管理员参数
        clean_sync_rows: 参数值
    """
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
    """测试trigger判断blocked在线数据判断off信息"""
    response = client.post("/api/v1/admin/sync/official_content/run", headers=admin)
    assert response.status_code == 409
    assert "在线数据模式" in response.json()["detail"]

    unknown = client.post("/api/v1/admin/sync/not-a-task/run", headers=admin)
    assert unknown.status_code == 404


def test_sync_dashboard_requires_admin(client, student):
    """测试同步dashboardrequires管理员信息"""
    assert client.get("/api/v1/admin/sync", headers=student).status_code == 403
    assert client.post("/api/v1/admin/sync/latest_news/run", headers=student).status_code == 403


def _wipe_run_tables() -> None:
    """wipe运行tables信息"""
    con = sqlite3.connect(sqlite_file_path())
    try:
        con.execute("DELETE FROM sync_runs")
        con.execute("DELETE FROM latest_news_sync_runs")
        con.commit()
    finally:
        con.close()


class TestRunHistoryPruning:
    """DB-13：两张运行记录表只增不删，启动收口要裁剪到只留最新 N 条"""

    @pytest.fixture
    def clean_run_tables(self):
        """清理运行tables信息"""
        _wipe_run_tables()
        yield
        _wipe_run_tables()

    async def _fill(self, model, count: int, **extra) -> list[int]:
        """fill信息"""
        async with async_session() as session:
            ids = []
            for _ in range(count):
                row = model(trigger="test", status="completed", **extra)
                session.add(row)
                await session.flush()
                ids.append(row.id)
            await session.commit()
            return ids

    async def _all_ids(self, model) -> list[int]:
        """allids信息"""
        async with async_session() as session:
            return list((await session.execute(select(model.id).order_by(model.id))).scalars())

    async def test_prune_keeps_only_latest_rows(self, monkeypatch, clean_run_tables):
        """测试prune保持latest行信息

        Args:
            monkeypatch: 参数值
            clean_run_tables: 参数值
        """
        from app.services import sync_admin_service as sas

        # 阈值调小到 5 才能在测试里造出超额数据（生产值是 1000）
        monkeypatch.setattr(sas, "_MAX_SYNC_RUN_ROWS", 5)
        generic_ids = await self._fill(SyncRun, 8, task="test")
        latest_ids = await self._fill(LatestNewsSyncRun, 8)

        async with async_session() as session:
            removed = await sas.prune_run_history(session)

        assert removed == 6  # 两张表各删 3 条
        # `_all_ids` 按 id 升序返回；留下的必须是 id 最大的那批（最新写入）
        assert await self._all_ids(SyncRun) == sorted(generic_ids)[-5:]
        assert await self._all_ids(LatestNewsSyncRun) == sorted(latest_ids)[-5:]

    async def test_prune_noop_below_threshold(self, monkeypatch, clean_run_tables):
        """测试prunenoopbelowthreshold信息"""
        from app.services import sync_admin_service as sas

        monkeypatch.setattr(sas, "_MAX_SYNC_RUN_ROWS", 5)
        generic_ids = await self._fill(SyncRun, 3, task="test")

        async with async_session() as session:
            assert await sas.prune_run_history(session) == 0
        assert await self._all_ids(SyncRun) == generic_ids

    async def test_mark_interrupted_runs_also_prunes(self, monkeypatch, clean_run_tables):
        """启动收口链上的裁剪：mark_interrupted_runs 必须顺带裁历史（单进程一次）"""
        from app.services import sync_admin_service as sas

        monkeypatch.setattr(sas, "_MAX_SYNC_RUN_ROWS", 5)
        await self._fill(SyncRun, 8, task="test")
        # 一条上一进程遗留的 running 记录，启动时先标 failed 再被裁剪逻辑处理
        async with async_session() as session:
            session.add(SyncRun(task="catalog_highlights", trigger="scheduled", status="running"))
            await session.commit()

        async with async_session() as session:
            await sas.mark_interrupted_runs(session)

        ids = await self._all_ids(SyncRun)
        assert len(ids) == 5


class TestConfigurableSyncLoop:
    """BE-11：三处后台循环共用的壳——读配置、启停、异常不中断循环"""

    @pytest.fixture
    def fast_poll(self, monkeypatch):
        # 生产值 60 秒；测试里把轮询间隔和任务间隔都压到毫秒级
        """fastpoll信息"""
        from app.services import sync_admin_service as sas

        monkeypatch.setattr(sas, "DISABLED_POLL_SECONDS", 0.01)

    @staticmethod
    def _settings_source(rounds: list[dict]):
        """settings来源信息"""

        async def fake_get_loop_setting(session_factory, task):
            """fake获取loopsetting信息"""
            if not rounds:
                # 用 CancelledError 结束循环：与进程关闭时的取消路径一致
                raise asyncio.CancelledError
            return rounds.pop(0)

        return fake_get_loop_setting

    async def test_disabled_task_polls_without_running_work(self, fast_poll, monkeypatch):
        """测试disabled任务pollsrunningwork信息

        Args:
            fast_poll: 参数值
            monkeypatch: 参数值
        """
        from app.services import sync_admin_service as sas

        rounds = [{"enabled": False, "interval_hours": 6.0} for _ in range(3)]
        monkeypatch.setattr(sas, "get_loop_setting", self._settings_source(rounds))
        calls: list[dict] = []

        async def work(setting):
            """work信息"""
            calls.append(setting)

        with pytest.raises(asyncio.CancelledError):
            await sas.configurable_sync_loop(async_session, "catalog_highlights", work)
        assert calls == []

    async def test_enabled_task_runs_work_and_records_sync_run(self, fast_poll, monkeypatch, clean_sync_rows):
        """测试enabled任务runsworkrecords同步运行信息

        Args:
            fast_poll: 参数值
            monkeypatch: 参数值
            clean_sync_rows: 参数值

        Returns:
            处理结果
        """
        from app.services import sync_admin_service as sas

        rounds = [{"enabled": True, "interval_hours": 0.00001, "months": 12}]
        monkeypatch.setattr(sas, "get_loop_setting", self._settings_source(rounds))
        seen: list[dict] = []

        async def work(setting):
            """work信息"""
            seen.append(setting)
            return "success", {"items": 3}

        with pytest.raises(asyncio.CancelledError):
            await sas.configurable_sync_loop(async_session, "official_content", work)

        # work 收到的必须是本轮读到的配置（official_content 的 months 语义依赖它）
        assert len(seen) == 1 and seen[0]["months"] == 12
        async with async_session() as session:
            rows = list((await session.execute(select(SyncRun))).scalars())
        assert len(rows) == 1
        assert rows[0].task == "official_content"
        assert rows[0].trigger == "scheduled"
        assert rows[0].status == "success"
        assert rows[0].summary == {"items": 3}

    async def test_record_false_leaves_recording_to_work(self, fast_poll, monkeypatch, clean_sync_rows):
        """latest_news 模式：work 被直接 await，运行记录由它自己写，sync_runs 不新增"""
        from app.services import sync_admin_service as sas

        rounds = [{"enabled": True, "interval_hours": 0.00001}]
        monkeypatch.setattr(sas, "get_loop_setting", self._settings_source(rounds))
        calls: list[dict] = []

        async def work(setting):
            """work信息"""
            calls.append(setting)
            return "completed", {"fetched": 1}  # 返回值被壳忽略

        with pytest.raises(asyncio.CancelledError):
            await sas.configurable_sync_loop(async_session, "latest_news", work, record=False)

        assert len(calls) == 1
        async with async_session() as session:
            assert list((await session.execute(select(SyncRun))).scalars()) == []

    async def test_work_failure_does_not_stop_the_loop(self, fast_poll, monkeypatch, clean_sync_rows, caplog):
        """测试work失败does停止loop信息

        Args:
            fast_poll: 参数值
            monkeypatch: 参数值
            clean_sync_rows: 参数值
            caplog: 参数值

        Returns:
            处理结果

        Raises:
            item: 异常情形
        """
        from app.services import sync_admin_service as sas

        rounds = [{"enabled": True, "interval_hours": 0.00001} for _ in range(2)]
        monkeypatch.setattr(sas, "get_loop_setting", self._settings_source(rounds))
        outcomes = iter([RuntimeError("第一轮失败"), ("success", {"ok": 1})])

        async def work(setting):
            """work信息"""
            item = next(outcomes)
            if isinstance(item, Exception):
                raise item
            return item

        caplog.set_level(logging.ERROR, logger="app.services.sync_admin_service")
        with pytest.raises(asyncio.CancelledError):
            await sas.configurable_sync_loop(async_session, "catalog_highlights", work)

        assert "Scheduled catalog_highlights sync failed" in caplog.text
        async with async_session() as session:
            rows = list((await session.execute(select(SyncRun).order_by(SyncRun.id))).scalars())
        assert [row.status for row in rows] == ["failed", "success"]

    async def test_unknown_task_is_rejected(self):
        """测试未知任务判断rejected信息"""
        from app.services import sync_admin_service as sas

        async def work(setting):  # pragma: no cover - 不应被调用
            """work信息"""
            raise AssertionError

        with pytest.raises(ValueError):
            await sas.configurable_sync_loop(async_session, "not-a-task", work)

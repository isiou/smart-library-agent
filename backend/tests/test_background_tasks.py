"""
进程内长任务注册表与 202 回执契约，覆盖单飞、状态迁移、重启收尾与结果落快照
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

from app.services import task_service


@pytest.fixture(autouse=True)
def _reset_task_registry():
    """
    注册表是进程内状态，用例之间必须清空，否则上一个用例会占着同一个 key
    """
    task_service.reset_tasks()
    yield
    task_service.reset_tasks()


async def _wait_status(task_id: str, statuses: set[str], *, timeout: float = 5.0) -> dict:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        task = task_service.get_task(task_id)
        if task is not None and task["status"] in statuses:
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 没有进入 {sorted(statuses)}")


async def _wait_gate(gate: threading.Event, *, timeout: float = 5.0) -> None:
    """
    等待主线程放行；用轮询而不是阻塞线程，取消时才不会卡住事件循环
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not gate.is_set() and loop.time() < deadline:
        await asyncio.sleep(0.01)


def _simulate_process_restart() -> None:
    """
    模拟新进程：丢掉内存注册表，下次访问时从快照重新载入
    """
    task_service._tasks.clear()
    task_service._active_by_key.clear()
    task_service._loaded = False


class TestTaskLifecycle:
    async def test_pending_running_done_and_progress(self):
        gate = threading.Event()
        progressed = asyncio.Event()

        async def work(task_id: str) -> dict:
            task_service.update_progress(task_id, 40)
            progressed.set()
            await _wait_gate(gate)
            return {"items": [1, 2, 3]}

        record = task_service.start_task("测试任务", "test:done", work)
        # 协程还没被调度时就是 pending，202 回执里的 status 正是这个值
        assert task_service.get_task(record.id)["status"] == task_service.PENDING

        await progressed.wait()
        task = task_service.get_task(record.id)
        assert task["status"] == task_service.RUNNING
        assert task["progress"] == 40
        assert task["started_at"] and task["finished_at"] is None

        gate.set()
        task = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.DONE
        assert task["progress"] == 100
        assert task["result"] == {"items": [1, 2, 3]}
        assert task["error"] is None
        assert task["finished_at"]

    async def test_same_key_is_single_flight_and_released_on_finish(self):
        gate = threading.Event()
        started = asyncio.Event()

        async def work(task_id: str) -> None:
            started.set()
            await _wait_gate(gate)
            return None

        first = task_service.start_task("单飞任务", "test:single", work)
        await started.wait()

        with pytest.raises(task_service.TaskBusyError) as excinfo:
            task_service.start_task("单飞任务", "test:single", work)
        assert excinfo.value.key == "test:single"
        assert excinfo.value.task_id == first.id
        assert excinfo.value.payload() == {
            "detail": "任务正在运行",
            "task_id": first.id,
        }

        gate.set()
        await _wait_status(first.id, task_service.TERMINAL_STATUSES)

        # 完成后 key 释放，同一 key 可以再次启动
        again = task_service.start_task("单飞任务", "test:single", lambda task_id: asyncio.sleep(0))
        task = await _wait_status(again.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.DONE

    async def test_different_keys_run_in_parallel(self):
        gate = threading.Event()
        started = {"a": asyncio.Event(), "b": asyncio.Event()}

        def factory(name: str):
            async def work(task_id: str) -> dict:
                started[name].set()
                await _wait_gate(gate)
                return {"key": name}

            return work

        first = task_service.start_task("并行 A", "test:parallel:a", factory("a"))
        second = task_service.start_task("并行 B", "test:parallel:b", factory("b"))
        await asyncio.gather(started["a"].wait(), started["b"].wait())

        assert task_service.get_task(first.id)["status"] == task_service.RUNNING
        assert task_service.get_task(second.id)["status"] == task_service.RUNNING

        gate.set()
        done = await _wait_status(first.id, task_service.TERMINAL_STATUSES)
        assert done["result"] == {"key": "a"}
        done = await _wait_status(second.id, task_service.TERMINAL_STATUSES)
        assert done["result"] == {"key": "b"}

    async def test_failure_is_recorded_and_releases_key(self):
        async def boom(task_id: str) -> None:
            task_service.update_progress(task_id, 30)
            raise ValueError("模型输出无法解析")

        record = task_service.start_task("失败任务", "test:failed", boom)
        task = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.FAILED
        assert task["error"] == "模型输出无法解析"
        assert task["result"] is None
        assert task["finished_at"]

        # 失败路径同样释放 key；否则这个 key 会永远 409
        again = task_service.start_task("失败任务", "test:failed", lambda task_id: asyncio.sleep(0))
        assert (await _wait_status(again.id, task_service.TERMINAL_STATUSES))["status"] == task_service.DONE

    async def test_progress_is_ignored_after_terminal_state(self):
        record = task_service.start_task("快速任务", "test:quick", lambda task_id: asyncio.sleep(0))
        done = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task_service.update_progress(record.id, 10) is None
        assert task_service.get_task(record.id)["progress"] == done["progress"] == 100


class TestRestartRecovery:
    async def test_mark_interrupted_flips_stale_tasks_and_writes_snapshot(self):
        gate = threading.Event()
        started = asyncio.Event()

        async def work(task_id: str) -> dict:
            started.set()
            await _wait_gate(gate)
            return {"late": True}

        record = task_service.start_task("重启收尾", "test:restart", work)
        await started.wait()
        assert task_service.get_task(record.id)["status"] == task_service.RUNNING

        changed = task_service.mark_interrupted()
        assert changed >= 1
        task = task_service.get_task(record.id)
        assert task["status"] == task_service.INTERRUPTED
        assert task["error"] == task_service.INTERRUPTED_ERROR
        assert task["finished_at"]

        # 快照里也必须已经是 interrupted：重启后状态只能来自这份文件
        with open(task_service.snapshot_path(), encoding="utf-8") as fp:
            payload = json.load(fp)
        stored = next(item for item in payload["tasks"] if item["id"] == record.id)
        assert stored["status"] == task_service.INTERRUPTED
        assert stored["error"] == task_service.INTERRUPTED_ERROR

        # 协程晚一步返回不能把“已中断”改回 done：那次判定是进程重启的结论
        gate.set()
        await asyncio.sleep(0.05)
        assert task_service.get_task(record.id)["status"] == task_service.INTERRUPTED
        assert task_service.get_task(record.id)["result"] is None

    def test_snapshot_is_reloaded_from_disk(self):
        task_service.reset_tasks()
        with open(task_service.snapshot_path(), "w", encoding="utf-8") as fp:
            json.dump(
                {
                    "version": 1,
                    "updated_at": "2026-01-01T00:00:00+08:00",
                    "tasks": [
                        {
                            "id": "dead-task",
                            "name": "上次进程的任务",
                            "key": "graph_rebuild",
                            "status": "running",
                            "progress": 20,
                            "created_at": "2026-01-01T00:00:00+08:00",
                        }
                    ],
                },
                fp,
                ensure_ascii=False,
            )

        # 模拟重启：重新读文件，再收尾
        _simulate_process_restart()
        assert task_service.get_task("dead-task")["status"] == task_service.RUNNING
        assert task_service.mark_interrupted() == 1
        assert task_service.get_task("dead-task")["status"] == task_service.INTERRUPTED
        task_service.reset_tasks()


class TestResultSerialization:
    async def test_result_is_json_serializable_in_snapshot(self):
        from datetime import datetime

        async def work(task_id: str) -> dict:
            return {"at": datetime(2026, 1, 1, 12, 0), "rows": [{"id": 1}]}

        record = task_service.start_task("结果序列化", "test:json", work)
        task = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.DONE
        # 非原生类型降级为字符串，结果本身仍是纯数据
        assert isinstance(task["result"]["at"], str)
        json.dumps(task, ensure_ascii=False)

        # 终态快照经 to_thread 落盘：内存已到终态时，文件可能还差最后一次写入，
        # 轮询到快照追上内存为止（写入在 `_run_task` 返回前发起，只会晚几十毫秒）。
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        saved = None
        while loop.time() < deadline:
            with open(task_service.snapshot_path(), encoding="utf-8") as fp:
                stored = json.load(fp)
            saved = next((item for item in stored["tasks"] if item["id"] == record.id), None)
            if saved is not None and saved.get("result", {}).get("rows") == [{"id": 1}]:
                break
            await asyncio.sleep(0.01)
        assert saved is not None and saved["result"]["rows"] == [{"id": 1}]


class TestTaskEndpoints:
    def test_unknown_task_is_404(self, client, admin):
        assert client.get("/api/v1/admin/tasks/not-a-task", headers=admin).status_code == 404

    def test_student_cannot_read_tasks(self, client, student, admin):
        assert client.get("/api/v1/admin/tasks/not-a-task", headers=student).status_code == 403
        assert client.get("/api/v1/admin/tasks", headers=student).status_code == 403

    def test_list_can_filter_active_tasks(self, client, admin):
        response = client.get("/api/v1/admin/tasks?active=1", headers=admin)
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), list)

    def test_long_endpoint_returns_202_without_waiting_and_blocks_duplicates(
        self, client, admin, monkeypatch, wait_for_task
    ):
        from app.services import activity_service

        gate = threading.Event()
        started = threading.Event()

        async def slow_refine(session_factory, activity_ids, *, provider="", progress=None):
            started.set()
            while not gate.is_set():
                await asyncio.sleep(0.01)
            return {"done": 1, "failed": 0, "skipped": 0, "total": 1, "unverified_fields": []}

        monkeypatch.setattr(activity_service, "refine_many", slow_refine)

        clock = time.monotonic()
        first = client.post("/api/v1/activities/refine-batch", json={"ids": [1]}, headers=admin)
        elapsed = time.monotonic() - clock
        assert first.status_code == 202, first.text
        body = first.json()
        assert body["status"] == "pending"
        assert body["task_id"]
        assert body["location"] == f"/api/v1/admin/tasks/{body['task_id']}"
        # 端点不等任务：慢任务至少被 gate 卡住，请求本身必须立即返回
        assert elapsed < 2.0, f"端点等待了任务：{elapsed:.2f}s"

        assert started.wait(5), "后台任务没有启动"
        second = client.post("/api/v1/activities/refine-batch", json={"ids": [1]}, headers=admin)
        assert second.status_code == 409
        assert second.json() == {"detail": "任务正在运行", "task_id": body["task_id"]}

        gate.set()
        task = wait_for_task(client, admin, body["task_id"])
        assert task["status"] == "done"
        assert task["result"]["done"] == 1
        assert task["progress"] == 100

    def test_different_keys_are_accepted_concurrently(
        self, client, admin, graph_corpus, monkeypatch, wait_for_task
    ):
        from app.services import special_collection_service as scs

        gate = threading.Event()

        async def slow_rebuild(session, item, *, provider=""):
            while not gate.is_set():
                await asyncio.sleep(0.01)
            return 2

        monkeypatch.setattr(scs, "rebuild_graph_for_item", slow_rebuild)

        task_ids: list[str] = []
        for item_id in graph_corpus["item_ids"]:
            response = client.post(f"/api/v1/special-collections/{item_id}/extract", headers=admin)
            assert response.status_code == 202, response.text
            task_ids.append(response.json()["task_id"])
        assert len(set(task_ids)) == len(task_ids)

        gate.set()
        for task_id in task_ids:
            task = wait_for_task(client, admin, task_id)
            assert task["status"] == "done"
            assert task["result"]["triples"] == 2

    def test_extract_of_missing_item_is_still_404(self, client, admin):
        response = client.post("/api/v1/special-collections/99999999/extract", headers=admin)
        assert response.status_code == 404


def test_trim_evicts_inactive_tasks_after_active_prefix():
    """前几条都是活动任务时，_trim 仍要继续淘汰后面的终态任务。"""
    from app.services import task_service

    task_service._tasks.clear()
    task_service._tasks["active"] = task_service.TaskRecord(
        id="active", name="运行中", key="active", status=task_service.RUNNING
    )
    for index in range(task_service.TASK_LIMIT):
        task_id = f"done-{index}"
        task_service._tasks[task_id] = task_service.TaskRecord(
            id=task_id, name=task_id, key=task_id, status=task_service.DONE
        )

    task_service._trim()

    assert "active" in task_service._tasks
    assert len(task_service._tasks) <= task_service.TASK_LIMIT

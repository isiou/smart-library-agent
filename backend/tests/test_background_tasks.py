"""进程内长任务注册表与 202 回执契约：单飞、状态迁移、重启收尾与结果快照"""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

from app.services import task_service


@pytest.fixture(autouse=True)
def _reset_task_registry():
    """用例前后清空进程内任务注册表"""
    task_service.reset_tasks()
    yield
    task_service.reset_tasks()


async def _wait_status(
    task_id: str, statuses: set[str], *, timeout: float = 5.0
) -> dict:
    """轮询等待任务进入目标状态之一"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        task = task_service.get_task(task_id)
        if task is not None and task["status"] in statuses:
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 没有进入 {sorted(statuses)}")


async def _wait_gate(gate: threading.Event, *, timeout: float = 5.0) -> None:
    """轮询等待主线程放行，避免阻塞事件循环"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not gate.is_set() and loop.time() < deadline:
        await asyncio.sleep(0.01)


def _simulate_process_restart() -> None:
    """丢掉内存注册表，模拟新进程从快照重新载入"""
    task_service._tasks.clear()
    task_service._active_by_key.clear()
    task_service._loaded = False


class TestTaskLifecycle:
    """任务状态迁移、单飞与进度更新"""

    async def test_pending_running_done_and_progress(self):
        """任务依次经过 pending、running、done 并记录进度与结果"""
        gate = threading.Event()
        progressed = asyncio.Event()

        async def work(task_id: str) -> dict:
            """更新进度后等待放行的任务桩"""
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
        """同一 key 重复触发抛 TaskBusyError，完成后释放"""
        gate = threading.Event()
        started = asyncio.Event()

        async def work(task_id: str) -> None:
            """报告已启动后等待放行的任务桩"""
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
        again = task_service.start_task(
            "单飞任务", "test:single", lambda task_id: asyncio.sleep(0)
        )
        task = await _wait_status(again.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.DONE

    async def test_different_keys_run_in_parallel(self):
        """不同 key 的任务可并行运行"""
        gate = threading.Event()
        started = {"a": asyncio.Event(), "b": asyncio.Event()}

        def factory(name: str):
            """生成按名称报告启动事件的任务协程"""

            async def work(task_id: str) -> dict:
                """报告启动后等待放行的任务桩"""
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
        """失败记录错误文案并释放 key"""

        async def boom(task_id: str) -> None:
            """更新进度后抛异常的任务桩"""
            task_service.update_progress(task_id, 30)
            raise ValueError("模型输出无法解析")

        record = task_service.start_task("失败任务", "test:failed", boom)
        task = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.FAILED
        assert task["error"] == "模型输出无法解析"
        assert task["result"] is None
        assert task["finished_at"]

        # 失败路径同样释放 key；否则这个 key 会永远 409
        again = task_service.start_task(
            "失败任务", "test:failed", lambda task_id: asyncio.sleep(0)
        )
        assert (await _wait_status(again.id, task_service.TERMINAL_STATUSES))[
            "status"
        ] == task_service.DONE

    async def test_progress_is_ignored_after_terminal_state(self):
        """终态之后的进度更新被忽略"""
        record = task_service.start_task(
            "快速任务", "test:quick", lambda task_id: asyncio.sleep(0)
        )
        done = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task_service.update_progress(record.id, 10) is None
        assert task_service.get_task(record.id)["progress"] == done["progress"] == 100


class TestRestartRecovery:
    """进程重启的陈旧任务收尾与快照重载"""

    async def test_mark_interrupted_flips_stale_tasks_and_writes_snapshot(self):
        """mark_interrupted 把运行中任务标为中断并写入快照"""
        gate = threading.Event()
        started = asyncio.Event()

        async def work(task_id: str) -> dict:
            """报告已启动后等待放行的任务桩"""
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
        """注册表从快照文件重载并收尾陈旧任务"""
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
    """任务结果的 JSON 序列化与快照落盘"""

    async def test_result_is_json_serializable_in_snapshot(self):
        """非原生类型降级为字符串，结果可 JSON 序列化并落快照"""
        from datetime import datetime

        async def work(task_id: str) -> dict:
            """返回含 datetime 结果的任务桩"""
            return {"at": datetime(2026, 1, 1, 12, 0), "rows": [{"id": 1}]}

        record = task_service.start_task("结果序列化", "test:json", work)
        task = await _wait_status(record.id, task_service.TERMINAL_STATUSES)
        assert task["status"] == task_service.DONE
        # 非原生类型降级为字符串，结果本身仍是纯数据
        assert isinstance(task["result"]["at"], str)
        json.dumps(task, ensure_ascii=False)

        # 快照异步落盘，轮询直到文件追上内存终态
        loop = asyncio.get_running_loop()
        # fsync 在 8 进程并行时可能排队数秒；上限放宽到 15s，断言仍是「等到内存终态落盘」
        deadline = loop.time() + 15.0
        saved = None
        while loop.time() < deadline:
            # Windows 上读句柄未关闭时，后台线程的 os.replace 会失败
            with task_service._PERSIST_LOCK, open(
                task_service.snapshot_path(), encoding="utf-8"
            ) as fp:
                stored = json.load(fp)
            saved = next(
                (item for item in stored["tasks"] if item["id"] == record.id), None
            )
            # 快照可能停在 running（result=nil）的中间态，继续等下一次落盘
            result = saved.get("result") if isinstance(saved, dict) else None
            if isinstance(result, dict) and result.get("rows") == [{"id": 1}]:
                break
            await asyncio.sleep(0.01)
        assert saved is not None and (saved.get("result") or {}).get("rows") == [
            {"id": 1}
        ], (
            f"snapshot={task_service.snapshot_path()} "
            f"ids={[item['id'] for item in stored['tasks']]} record={record.id}"
        )


class TestTaskEndpoints:
    """任务查询端点的权限与 202 回执"""

    def test_unknown_task_is_404(self, client, admin):
        """查询未知任务返回 404"""
        assert (
            client.get("/api/v1/admin/tasks/not-a-task", headers=admin).status_code
            == 404
        )

    def test_student_cannot_read_tasks(self, client, student, admin):
        """学生读取任务端点返回 403"""
        assert (
            client.get("/api/v1/admin/tasks/not-a-task", headers=student).status_code
            == 403
        )
        assert client.get("/api/v1/admin/tasks", headers=student).status_code == 403

    def test_list_can_filter_active_tasks(self, client, admin):
        """任务列表可按 active 过滤活动任务"""
        response = client.get("/api/v1/admin/tasks?active=1", headers=admin)
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), list)

    def test_long_endpoint_returns_202_without_waiting_and_blocks_duplicates(
        self, client, admin, monkeypatch, wait_for_task
    ):
        """长任务端点立即返回 202，重复触发返回 409"""
        from app.services import activity_service

        gate = threading.Event()
        started = threading.Event()

        async def slow_refine(
            session_factory, activity_ids, *, provider="", progress=None
        ):
            """受 gate 控制的批量整理桩"""
            started.set()
            while not gate.is_set():
                await asyncio.sleep(0.01)
            return {
                "done": 1,
                "failed": 0,
                "skipped": 0,
                "total": 1,
                "unverified_fields": [],
            }

        monkeypatch.setattr(activity_service, "refine_many", slow_refine)

        clock = time.monotonic()
        first = client.post(
            "/api/v1/activities/refine-batch", json={"ids": [1]}, headers=admin
        )
        elapsed = time.monotonic() - clock
        assert first.status_code == 202, first.text
        body = first.json()
        assert body["status"] == "pending"
        assert body["task_id"]
        assert body["location"] == f"/api/v1/admin/tasks/{body['task_id']}"
        # 端点不等任务：慢任务至少被 gate 卡住，请求本身必须立即返回
        assert elapsed < 2.0, f"端点等待了任务：{elapsed:.2f}s"

        assert started.wait(5), "后台任务没有启动"
        second = client.post(
            "/api/v1/activities/refine-batch", json={"ids": [1]}, headers=admin
        )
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
        """不同特藏条目的抽取任务可并行受理"""
        from app.services import special_collection_service as scs

        gate = threading.Event()

        async def slow_rebuild(session, item, *, provider=""):
            """受 gate 控制的图谱重建桩"""
            while not gate.is_set():
                await asyncio.sleep(0.01)
            return 2

        monkeypatch.setattr(scs, "rebuild_graph_for_item", slow_rebuild)

        task_ids: list[str] = []
        for item_id in graph_corpus["item_ids"]:
            response = client.post(
                f"/api/v1/special-collections/{item_id}/extract", headers=admin
            )
            assert response.status_code == 202, response.text
            task_ids.append(response.json()["task_id"])
        assert len(set(task_ids)) == len(task_ids)

        gate.set()
        for task_id in task_ids:
            task = wait_for_task(client, admin, task_id)
            assert task["status"] == "done"
            assert task["result"]["triples"] == 2

    def test_extract_of_missing_item_is_still_404(self, client, admin):
        """抽取不存在的特藏条目返回 404"""
        response = client.post(
            "/api/v1/special-collections/99999999/extract", headers=admin
        )
        assert response.status_code == 404


def test_trim_evicts_inactive_tasks_after_active_prefix():
    """前几条都是活动任务时，_trim 仍要继续淘汰后面的终态任务"""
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

"""进程内长任务注册表：状态、单飞 key、进度与重启收尾。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from app.config import sqlite_file_path
from app.utils.datetimes import now_local_iso


logger = logging.getLogger(__name__)

PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
INTERRUPTED = "interrupted"

ACTIVE_STATUSES = frozenset({PENDING, RUNNING})
TERMINAL_STATUSES = frozenset({DONE, FAILED, INTERRUPTED})

INTERRUPTED_ERROR = "服务重启，任务中断"

TASK_LIMIT = 100
SNAPSHOT_VERSION = 1
API_PREFIX = "/api/v1/admin/tasks"

KEY_GRAPH_REBUILD = "graph_rebuild"
KEY_CURATION = "curation"
KEY_ACTIVITY_REFINE = "activity_refine_batch"
KEY_ACTIVITY_IMPORT = "activity_import"
KEY_COMMUNITY_RECOMPUTE = "community_recompute"
KEY_CATALOG_HIGHLIGHTS = "catalog_highlights_refresh"
KEY_SPECIAL_REINDEX = "special_reindex"


def special_extract_key(item_id: int) -> str:
    """单条特藏重抽的 key：同一条目单飞，不同条目可并行。"""
    return f"special_extract:{item_id}"


TaskFactory = Callable[[str], Any]


@dataclass
class TaskRecord:
    """一个长任务的状态。字段与快照、管理员端点返回的键一一对应。"""

    id: str
    name: str
    key: str
    status: str = PENDING
    progress: int = 0
    created_at: str = field(default_factory=now_local_iso)
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """转成可序列化字典。"""
        return asdict(self)


class TaskBusyError(RuntimeError):
    """同一 key 已有任务在运行。`task_id` 指向占用该 key 的任务。"""

    def __init__(self, key: str, task_id: str):
        super().__init__("任务正在运行")
        self.key = key
        self.task_id = task_id

    def payload(self) -> dict[str, str]:
        """409 响应体：detail 是固定文案，另带占住 key 的 task_id 供前端轮询。"""
        return {"detail": "任务正在运行", "task_id": self.task_id}


_tasks: dict[str, TaskRecord] = {}
_active_by_key: dict[str, str] = {}
_loaded = False
# 快照写入串行化：线程池与事件循环两类调用可能同时写盘。
_PERSIST_LOCK = threading.Lock()


# 路径与快照


def snapshot_path() -> str:
    """快照落在 SQLite 文件所在目录，默认即 `backend/data/background_tasks.json`。"""
    return os.path.join(os.path.dirname(sqlite_file_path()), "background_tasks.json")


def _fallback(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    return str(value)


def _jsonable(value: Any) -> Any:
    """把任务结果归一成可写进快照的纯数据，非原生类型降级为字符串。"""
    if value is None:
        return None
    return json.loads(json.dumps(value, ensure_ascii=False, default=_fallback))


def _persist() -> None:
    """原子写快照：先写同目录临时文件，再 `os.replace` 覆盖。"""
    with _PERSIST_LOCK:
        path = snapshot_path()
        payload = {
            "version": SNAPSHOT_VERSION,
            "updated_at": now_local_iso(),
            "tasks": [record.to_dict() for record in _tasks.values()],
        }
        tmp_path = ""
        directory = os.path.dirname(path) or "."
        try:
            os.makedirs(directory, exist_ok=True)
            handle, tmp_path = tempfile.mkstemp(prefix=".background_tasks.", suffix=".tmp", dir=directory)
            with os.fdopen(handle, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, ensure_ascii=False)
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp_path, path)
        except (OSError, TypeError, ValueError):
            logger.warning("后台任务快照写入失败：%s", path, exc_info=True)
            if tmp_path:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_path)


def _load_from_disk() -> None:
    """启动时读入快照，坏快照只记日志不挡启动。"""
    path = snapshot_path()
    try:
        with open(path, encoding="utf-8") as fp:
            payload = json.load(fp)
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        # 快照坏了不能挡住启动；任务表退化为空，下一轮写入会覆盖它。
        logger.warning("后台任务快照读取失败，已忽略：%s", path, exc_info=True)
        return

    known = {item.name for item in fields(TaskRecord)}
    for raw in payload.get("tasks") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        record = TaskRecord(**{key: value for key, value in raw.items() if key in known})
        _tasks[record.id] = record


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    _load_from_disk()


def _trim() -> None:
    """只保留最近 100 条，运行中的任务不淘汰。"""
    excess = len(_tasks) - TASK_LIMIT
    if excess <= 0:
        return
    for task_id in list(_tasks):
        if excess <= 0:
            break
        if _tasks[task_id].status in ACTIVE_STATUSES:
            continue
        _tasks.pop(task_id, None)
        excess -= 1


# 查询


def get_task(task_id: str) -> dict[str, Any] | None:
    """按 id 返回任务状态字典，不存在时返回 None。"""
    _ensure_loaded()
    record = _tasks.get(task_id)
    return record.to_dict() if record else None


def list_tasks(*, active_only: bool = False) -> list[dict[str, Any]]:
    """任务列表，最新的在前。`active_only` 只返回 pending / running。"""
    _ensure_loaded()
    records = list(_tasks.values())
    if active_only:
        records = [record for record in records if record.status in ACTIVE_STATUSES]
    return [record.to_dict() for record in reversed(records)]


def accepted(record: TaskRecord) -> dict[str, str]:
    """202 响应体：任务 id、初始状态与查询地址。"""
    return {
        "task_id": record.id,
        "status": record.status,
        "location": f"{API_PREFIX}/{record.id}",
    }


# 生命周期


def start_task(name: str, key: str, coro_factory: TaskFactory) -> TaskRecord:
    """登记并启动一个后台任务，同一 key 正在运行则抛 `TaskBusyError`。

    Args:
        name: 任务展示名。
        key: 单飞 key，同一业务对象共用。
        coro_factory: 接收任务 id、返回协程的工厂。

    Raises:
        TaskBusyError: 同一 key 已有任务在运行。
    """
    _ensure_loaded()
    busy_id = _active_by_key.get(key)
    if busy_id:
        raise TaskBusyError(key, busy_id)

    record = TaskRecord(id=uuid.uuid4().hex, name=name, key=key)
    _tasks[record.id] = record
    _active_by_key[key] = record.id
    _trim()
    _persist()

    # 惰性导入：`app.main` 在装配路由时会导入本模块，模块级导入会成环。
    from app.main import track_background_task

    started: asyncio.Task = track_background_task(_run_task(record, coro_factory))
    # 协程在被调度前就失败（例如工厂本身抛错）时，记录仍要落到终态。
    started.add_done_callback(lambda _task: _settle(record))
    return record


async def _run_task(record: TaskRecord, coro_factory: TaskFactory) -> None:
    """执行任务协程并把状态与结果落到快照。"""
    record.status = RUNNING
    record.started_at = now_local_iso()
    # 快照写盘含 fsync，在协程里直接调用会阻塞事件循环，统一下放线程。
    await asyncio.to_thread(_persist)
    try:
        result = await coro_factory(record.id)
    except asyncio.CancelledError:
        _mark(record, INTERRUPTED, error=INTERRUPTED_ERROR)
        raise
    except Exception as exc:
        logger.exception("后台任务失败：%s（%s）", record.name, record.key)
        _mark(record, FAILED, error=_short_error(exc))
    else:
        # 已被 mark_interrupted 判死的记录不因协程晚返回而改成 done。
        if record.status == RUNNING:
            record.result = _jsonable(result)
            _mark(record, DONE, progress=100)
    finally:
        _release(record)
        await asyncio.to_thread(_persist)


def _mark(record: TaskRecord, status: str, *, progress: int | None = None, error: str | None = None) -> None:
    """更新状态与进度，终态记录不再改动。"""
    if record.status in TERMINAL_STATUSES:
        return
    record.status = status
    if progress is not None:
        record.progress = progress
    if error is not None:
        record.error = error
    if record.finished_at is None:
        record.finished_at = now_local_iso()


def _settle(record: TaskRecord) -> None:
    """兜底收尾：协程在进入 `_run_task` 之前就被取消或抛错时，记录仍要释放。"""
    if record.status in ACTIVE_STATUSES:
        record.status = INTERRUPTED
        record.error = INTERRUPTED_ERROR
        record.finished_at = now_local_iso()
        _release(record)
        _persist()


def _release(record: TaskRecord) -> None:
    if _active_by_key.get(record.key) == record.id:
        _active_by_key.pop(record.key, None)


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:500]


def update_progress(task_id: str, progress: int) -> dict[str, Any] | None:
    """更新进度（0–100），终态任务不再接受更新，快照按 5% 步进落盘。"""
    _ensure_loaded()
    record = _tasks.get(task_id)
    if record is None or record.status not in ACTIVE_STATUSES:
        return None
    try:
        value = int(progress)
    except (TypeError, ValueError):
        return record.to_dict()
    value = max(0, min(value, 100))
    if value != record.progress:
        record.progress = value
        if value % 5 == 0 or value >= 100:
            _persist()
    return record.to_dict()


def mark_interrupted() -> int:
    """启动时把上一次进程留下的 pending/running 全部标为中断，返回改动条数。"""
    _ensure_loaded()
    changed = 0
    finished_at = now_local_iso()
    for record in _tasks.values():
        if record.status not in ACTIVE_STATUSES:
            continue
        record.status = INTERRUPTED
        record.error = INTERRUPTED_ERROR
        record.finished_at = finished_at
        changed += 1
    _active_by_key.clear()
    if changed:
        _persist()
    return changed


def reset_tasks() -> None:
    """清空注册表与快照文件。用于测试隔离，也可在本地演示前手动重置。"""
    global _loaded
    _tasks.clear()
    _active_by_key.clear()
    _loaded = True
    with contextlib.suppress(OSError):
        os.remove(snapshot_path())

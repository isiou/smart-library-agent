"""进程内长任务注册表，管理状态、单飞 key、进度与重启收尾"""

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

from app.config import TASK_SNAPSHOT_PATH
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
    """生成单条特藏重抽的单飞 key，不同条目可并行

    Args:
        item_id: 整数结果

    Returns:
        文本结果
    """
    return f"special_extract:{item_id}"


TaskFactory = Callable[[str], Any]


@dataclass
class TaskRecord:
    """一条长任务的状态记录，字段与快照及管理员端点返回键对应"""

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
        """转换为可序列化字典

        Returns:
            处理结果
        """
        return asdict(self)


class TaskBusyError(RuntimeError):
    """同一 key 已有任务运行时的冲突异常，task_id 指向占用任务"""

    def __init__(self, key: str, task_id: str):
        """初始化信息"""
        super().__init__("任务正在运行")
        self.key = key
        self.task_id = task_id

    def payload(self) -> dict[str, str]:
        """构造 409 响应体，含固定 detail 与供前端轮询的 task_id

        Returns:
            处理结果
        """
        return {"detail": "任务正在运行", "task_id": self.task_id}


_tasks: dict[str, TaskRecord] = {}
_active_by_key: dict[str, str] = {}
_loaded = False
# 快照写入串行化，线程池与事件循环调用可能同时写盘
_PERSIST_LOCK = threading.Lock()


# 路径与快照


def snapshot_path() -> str:
    """返回任务快照文件路径，默认位于 `backend/data/runtime/background_tasks.json`

    Returns:
        文本结果
    """
    return TASK_SNAPSHOT_PATH


def _fallback(value: Any) -> Any:
    """兜底信息"""
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    return str(value)


def _jsonable(value: Any) -> Any:
    """将任务结果归一为可写快照的纯数据，非原生类型降级为字符串"""
    if value is None:
        return None
    return json.loads(json.dumps(value, ensure_ascii=False, default=_fallback))


def _persist() -> None:
    """原子写入任务快照，先写同目录临时文件再用 `os.replace` 覆盖"""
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
    """启动时读入任务快照，坏快照只告警不阻挡启动"""
    path = snapshot_path()
    try:
        with open(path, encoding="utf-8") as fp:
            payload = json.load(fp)
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        # 坏快照不阻挡启动，任务表退化为空并由下一轮写入覆盖
        logger.warning("后台任务快照读取失败，已忽略：%s", path, exc_info=True)
        return

    known = {item.name for item in fields(TaskRecord)}
    for raw in payload.get("tasks") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        record = TaskRecord(**{key: value for key, value in raw.items() if key in known})
        _tasks[record.id] = record


def _ensure_loaded() -> None:
    """确保loaded信息"""
    global _loaded
    if _loaded:
        return
    _loaded = True
    _load_from_disk()


def _trim() -> None:
    """将任务记录裁剪至最近 100 条，保留运行中任务"""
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
    """按 id 返回任务状态字典，不存在返回 None

    Args:
        task_id: 文本结果

    Returns:
        处理结果
    """
    _ensure_loaded()
    record = _tasks.get(task_id)
    return record.to_dict() if record else None


def list_tasks(*, active_only: bool = False) -> list[dict[str, Any]]:
    """返回任务列表，最新在前，`active_only` 仅返回 pending 与 running

    Args:
        active_only: 布尔结果

    Returns:
        处理结果
    """
    _ensure_loaded()
    records = list(_tasks.values())
    if active_only:
        records = [record for record in records if record.status in ACTIVE_STATUSES]
    return [record.to_dict() for record in reversed(records)]


def accepted(record: TaskRecord) -> dict[str, str]:
    """构造 202 响应体，含任务 id、初始状态与查询地址

    Args:
        record: 记录参数

    Returns:
        处理结果
    """
    return {
        "task_id": record.id,
        "status": record.status,
        "location": f"{API_PREFIX}/{record.id}",
    }


# 生命周期


def start_task(name: str, key: str, coro_factory: TaskFactory) -> TaskRecord:
    """登记并启动后台任务，同一 key 正在运行时抛出 `TaskBusyError`

    Args:
        name: 任务展示名
        key: 单飞 key，同一业务对象共用
        coro_factory: 接收任务 id 并返回协程的工厂

    Raises:
        TaskBusyError: 同一 key 已有任务在运行

    Returns:
        处理结果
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

    # 惰性导入以避免 `app.main` 装配路由时的循环依赖
    from app.services.task_tracker import track_background_task

    started: asyncio.Task = track_background_task(_run_task(record, coro_factory))
    # 协程调度前失败时记录仍需落到终态
    started.add_done_callback(lambda _task: _settle(record))
    return record


async def _run_task(record: TaskRecord, coro_factory: TaskFactory) -> None:
    """执行任务协程并将状态与结果写入快照"""
    record.status = RUNNING
    record.started_at = now_local_iso()
    # 快照写盘含 fsync，需下放线程以免阻塞事件循环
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
        # 已判定中断的记录不因协程晚返回改为 done
        if record.status == RUNNING:
            record.result = _jsonable(result)
            _mark(record, DONE, progress=100)
    finally:
        _release(record)
        await asyncio.to_thread(_persist)


def _mark(
    record: TaskRecord,
    status: str,
    *,
    progress: int | None = None,
    error: str | None = None,
) -> None:
    """更新任务状态与进度，终态记录不再改动"""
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
    """兜底释放协程进入 `_run_task` 前即失败的任务记录"""
    if record.status in ACTIVE_STATUSES:
        record.status = INTERRUPTED
        record.error = INTERRUPTED_ERROR
        record.finished_at = now_local_iso()
        _release(record)
        _persist()


def _release(record: TaskRecord) -> None:
    """release信息"""
    if _active_by_key.get(record.key) == record.id:
        _active_by_key.pop(record.key, None)


def _short_error(exc: BaseException) -> str:
    """short错误信息"""
    text = str(exc).strip() or exc.__class__.__name__
    return text[:500]


def update_progress(task_id: str, progress: int) -> dict[str, Any] | None:
    """更新 0 至 100 的任务进度，终态任务不接受更新，快照按 5% 步进落盘

    Args:
        task_id: 文本结果
        progress: 整数结果

    Returns:
        处理结果
    """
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
    """将上次进程遗留的 pending 与 running 任务标为中断并返回条数

    Returns:
        整数结果
    """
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
    """清空任务注册表与快照文件，用于测试隔离或本地演示重置"""
    global _loaded
    _tasks.clear()
    _active_by_key.clear()
    _loaded = True
    with contextlib.suppress(OSError):
        os.remove(snapshot_path())

"""长任务的响应模型：202 受理回执与任务状态。"""

from typing import Any

from pydantic import BaseModel


class TaskAcceptedOut(BaseModel):
    """`POST` 长任务端点的 202 回执。"""

    task_id: str
    status: str
    location: str


class TaskConflictOut(BaseModel):
    """长任务端点撞上同 key 进行中任务的 409 响应体。"""

    detail: str
    task_id: str


class BackgroundTaskOut(BaseModel):
    """一个长任务的状态快照。"""

    id: str
    name: str
    key: str
    status: str
    progress: int
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    error: str | None = None

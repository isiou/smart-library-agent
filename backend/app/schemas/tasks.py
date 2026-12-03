"""长任务响应模型"""

from typing import Any

from pydantic import BaseModel


class TaskAcceptedOut(BaseModel):
    """长任务受理回执"""

    task_id: str
    status: str
    location: str


class TaskConflictOut(BaseModel):
    """任务冲突响应体"""

    detail: str
    task_id: str


class BackgroundTaskOut(BaseModel):
    """长任务状态快照"""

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

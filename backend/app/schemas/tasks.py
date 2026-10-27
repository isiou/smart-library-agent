"""长任务的响应模型：202 受理回执与任务状态。

端点只返回受理结果，真正的执行结果与失败原因通过
`GET /api/v1/admin/tasks/{task_id}` 读取，因此状态里的 `result` 是多态的
（各任务自己的字典或列表），校验留给各任务自身。
"""

from typing import Any

from pydantic import BaseModel


class TaskAcceptedOut(BaseModel):
    """`POST` 长任务端点的 202 回执。"""

    task_id: str
    status: str
    location: str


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

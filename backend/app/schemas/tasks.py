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


class TaskConflictOut(BaseModel):
    """长任务端点撞上同 key 进行中任务的 409 响应体。

    前端 `useBackgroundTask` 在 409 时读取 `task_id` 接管既有任务的轮询，
    所以这两个键是**对外契约**而非错误详情：改键名或删 `task_id` 会让
    页面在任务已存在时丢失接管能力。各端点经 `responses={409: ...}`
    声明本模型（`JSONResponse` 不走 response_model 校验，声明仅供
    OpenAPI 与契约测试引用）。
    """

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

# API 风格约定

本文件是后端 HTTP 接口的风格约定，不是对现有接口的强制重写清单。目标是在不破坏
`/api/v1` 兼容性的前提下，让新端点保持一致、可预测、可测试。

## 1. 适用范围

- 所有新端点默认采用“资源型 REST”；领域动作允许作为明确的 RPC 例外。
- 既有端点保留原路径与响应形状；需要更 REST 的入口时，新增集合查询别名，
  旧路径作为兼容别名，不直接删除。
- 本约定不改变鉴权模型、数据库结构或业务语义。

## 2. 资源型端点

资源使用复数名词，标识放在路径中：

| 操作     | 方法与路径                               | 成功状态                     |
| -------- | ---------------------------------------- | ---------------------------- |
| 集合查询 | `GET /api/v1/books?q=...&page=1&size=20` | 200                          |
| 单条读取 | `GET /api/v1/books/{book_id}`            | 200                          |
| 创建     | `POST /api/v1/books`                     | 201 + `Location`             |
| 部分更新 | `PATCH /api/v1/books/{book_id}`          | 200                          |
| 整体替换 | `PUT /api/v1/books/{book_id}`            | 200                          |
| 删除     | `DELETE /api/v1/books/{book_id}`         | 204 或 200（旧端点保持原状） |

约定：

- 过滤、排序、分页用查询参数表达，不再新建 `/search` 子路径；`/search` 只作为兼容别名。
- 新增部分更新端点一律用 `PATCH`；`PUT` 只用于整体替换。旧端点的部分更新语义保留，
  在文档中标注为兼容行为。
- 创建成功后返回资源表示与 `Location` 响应头；如果返回 202，则 `Location` 指向任务资源。
- 删除成功优先 204；旧端点返回 `{"deleted": true}` 时保持兼容，不强制改。

## 3. 命令型端点（允许的 RPC）

以下领域动作不适合硬套 CRUD，作为明确的 RPC 例外保留：

- 认证：`POST /api/v1/auth/login`（OAuth2 密码表单）。
- 对话：`POST /api/v1/chat/messages`（SSE 流式响应）。
- 检索：语义检索、图谱聚焦、跨集合搜索。
- AI 生成：策展、阅读推广、关系抽取、活动整理。
- 运维动作：索引重建、图谱重建、社群重算、同步触发、缓存刷新。
- 批量导入：公众号链接导入、PDF 上传。

命令端点必须满足：

1. 路径使用 `POST /资源/{id}/动作` 或 `POST /admin/任务/动作`，动作名是动词短语；
2. 需要管理员或特定权限的显式声明；
3. 耗时超过数秒的返回 **202 + 任务资源**，不在请求线程里同步等待；
4. 重复触发要有明确语义：同一 key 409，不同 key 可并行；
5. 响应与错误都要可 JSON 序列化，错误不泄露内部异常。

## 4. 分页与过滤

新端点统一使用 1-based `page` 与 `size`，并有上限：

```python
offset, limit = page_window(page, size)  # app/utils/pagination.py
```

响应统一继承 `app.schemas.pagination.PageOut[T]`：

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "size": 20
}
```

- 旧端点可以保持原有响应形状；新增字段只能是加法，不能改名或删除。
- 过滤参数用资源字段名（`q`、`category`、`status`、`author`），不要用动作路径。
- 时间统一返回带 `+08:00` 的本地 ISO 字符串；前端固定按 Asia/Shanghai 展示。

## 5. 错误格式

- 继续使用 FastAPI `{"detail": ...}`，前端 `extractErrorMessage` 已兼容字符串与 422 数组。
- 新增端点禁止把 `str(exc)` 拼进 `detail`；记录日志并返回固定中文提示。
- 状态码约定：

| 状态码 | 含义                                                                   |
| ------ | ---------------------------------------------------------------------- |
| 400    | 请求语义无效（缺少必要输入等）                                         |
| 401    | 未登录或凭据失效                                                       |
| 403    | 已登录但权限不足                                                       |
| 404    | 资源不存在，或对无权查看的资源统一用 404                               |
| 409    | 状态冲突（重复触发任务、唯一键冲突、不可删除）                         |
| 422    | 参数校验失败（字段/枚举/长度）                                         |
| 429    | 限流，带 `Retry-After`                                                 |
| 503    | 依赖不可用（数据库、Chroma、模型、外部服务）                           |
| 503    | 环境能力未开启（功能开关关闭时的显式拒绝，与"依赖坏了"同码但文案区分） |
| 413    | 请求体超限（上传文件超过大小/页数上限）                                |

**向量化失败的口径例外**：内容写入类端点（知识/规章 create/update、公众号导入）在嵌入
失败时返回 2xx + `is_vectorized=false` + `index_warning` 提示，不因索引失败丢失正文；
显式重建端点（知识库单条/全部、规章单条）在依赖不可用时返回 503 固定文案；规章全量
重建逐条容错，全部失败也按 200 + `errors/failed` 计数返回。

后续若要切换 RFC 7807，只能做加法（增加 `type/title/status/instance`），保留 `detail`。

## 6. 异步任务

长任务统一使用任务资源：

1. `POST` 返回 `202 Accepted`，响应体至少包含 `task_id` 与 `location`；
2. `GET /api/v1/admin/tasks/{task_id}` 返回 `pending / running / done / failed / interrupted`；
3. 任务结果放在 `result`，错误放在 `error`；
4. 同一任务 key 运行中重复触发返回 409，并带当前 `task_id`；
5. 进程重启后把遗留 running/pending 标为 interrupted，不自动重放。

实现见 `app/services/task_service.py`。

## 7. 鉴权与版本

- 认证使用 `Authorization: Bearer <JWT>`；不使用 Cookie 会话。
- 全局前缀 `/api/v1`；变更优先做加法，废弃接口先文档标注，不直接删除。
- 管理员端点必须经过 `require_admin`；对同一端点“管理员多给数据”的判断统一走 `is_admin()`。

## 8. 新端点模板

### 集合查询

```python
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book
from app.database.session import get_session
from app.schemas.book import BookResponse, BookSearchResult
from app.utils import rate_limit
from app.utils.auth import get_optional_user
from app.utils.pagination import page_window

router = APIRouter(prefix="/api/v1/books", tags=["books"])


@router.get("", response_model=BookSearchResult)
async def browse_books(
    request: Request,
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="books_read")
    offset, limit = page_window(page, size)
    query = select(Book).where(Book.title.like(f"%{q}%"))
    total = (await session.scalar(select(func.count()).select_from(query.subquery()))) or 0
    rows = (await session.execute(query.order_by(Book.title).offset(offset).limit(limit))).scalars().all()
    return BookSearchResult(
        items=[BookResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        size=size,
    )
```

### 部分更新

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book
from app.database.session import get_session
from app.schemas.book import BookResponse, BookUpdate
from app.utils.auth import require_admin

router = APIRouter(prefix="/api/v1/books", tags=["books"])


@router.patch("/{book_id}", response_model=BookResponse)
async def update_book(
    book_id: int,
    body: BookUpdate,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    row = await session.get(Book, book_id)
    if row is None:
        raise HTTPException(status_code=404, detail="图书不存在")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    return row
```

### 异步命令

```python
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from app.schemas.tasks import TaskAcceptedOut
from app.services import task_service
from app.utils.auth import require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.post("/books/{book_id}/rebuild-index", response_model=TaskAcceptedOut, status_code=202)
async def rebuild_book_index(book_id: int, _admin=Depends(require_admin)):
    try:
        record = task_service.start_task(
            "重建书目索引",
            f"book_index:{book_id}",
            lambda task_id: _run_book_index_task(task_id, book_id),
        )
    except task_service.TaskBusyError as exc:
        return JSONResponse(status_code=409, content=exc.payload())
    return task_service.accepted(record)
```

上面的 `_run_book_index_task(task_id, book_id)` 必须在任务内新建 `async_session()`，
通过 `task_service.update_progress()` 回报进度，并返回可 JSON 序列化的结果。

## 9. 现有 RPC 例外

以下端点保留动作语义，不按资源 CRUD 重写：

- `POST /api/v1/auth/login`
- `POST /api/v1/chat/messages`
- `GET /api/v1/special-collections/semantic`
- `POST /api/v1/special-collections/reindex`
- `POST /api/v1/special-collections/{item_id}/extract`
- `POST /api/v1/special-collections/graph/rebuild`
- `POST /api/v1/activities/import-urls`
- `POST /api/v1/activities/refine-batch`
- `POST /api/v1/community/recompute`
- `POST /api/v1/memory/rebuild`
- `DELETE /api/v1/memory/reset`
- `POST /api/v1/space/refresh`
- `POST /api/v1/insights/collection/refresh`
- `POST /api/v1/admin/indexes/rebuild-all`
- `POST /api/v1/admin/indexes/{collection}/rebuild`
- `POST /api/v1/admin/indexes/clean-orphans`
- `POST /api/v1/admin/catalog/highlights/refresh`
- `POST /api/v1/admin/sync/{task}/run`

## 10. 新端点检查清单

- [ ] 路径是资源集合或单条资源，而不是新的 `/search` 子路径。
- [ ] 方法符合语义；部分更新用 PATCH，不用 PUT。
- [ ] 成功状态码正确；创建/异步返回 `Location`。
- [ ] 分页使用 `page_window()`，响应使用 `PageOut` 结构。
- [ ] 过滤参数有上限与类型校验；不允许无界 `size`。
- [ ] 错误 detail 是固定中文提示，异常只进日志。
- [ ] 管理员端点走 `require_admin`；公开读端点考虑 `READ_LIMIT`。
- [ ] 长任务走 `task_service.start_task()`，返回 202 + task_id。
- [ ] 新增/修改端点同步 `backend/README.md` 端点表，并跑 `check_docs.py --fix`。
- [ ] 有对应的成功、权限、空数据、错误路径测试。

# 全量审查后续实施方案（历史快照）

> **历史快照**：本文件记录的是 2026-10-27 的实施计划与执行结果，Phase 1–7 已完成，**不再作为当前计划源**。其中的工具数、端点数、测试数与文件行数是当时的验收值；当前事实以 `AGENTS.md`、`README.md`、`backend/README.md` 与代码为准。

日期：2026-10-27

本文件在当时作为后续实施的计划源；每完成一个阶段，更新“执行状态”并把验证结果追加到本文件。当前实施请以代码与 `AGENTS.md` 为准。

## 0. 已确认决策

- A1-3：公网 TLS 暂不补，当前定位本机/内网演示；增加启动保护与文档警示。
- A2-3：保留默认管理员 `admin/123456`，但必须在文档中明确仅限演示；不强制改密。
- A3-1：增加 `User.token_version`；改密/管理员重置时自增；普通登出不改服务端；旧 token 缺少版本号按 0 处理。
- A4-1-1：审计日志使用结构化文件日志，不建审计表。
- A4-2-2：`/health/live` 固定 200；`/health/ready` 检查 DB、Chroma、嵌入模型及 DeepSeek/OPAC，并注明逐项状态。核心依赖失败 503，外部依赖失败只标 degraded。
- A4-3-1：`ENABLE_API_DOCS` 控制 `/docs` 与 `/openapi.json`，默认 false。
- A5-1：馆藏分析、空间分析工具仅管理员可用；非管理员调用返回固定提示。
- A6-2：保留当前撮合披露字段，并增加用户可见性设置：`public / peers / private`，默认 `peers`；院系/专业默认隐藏，可单独开启。
- A7-1：access log 去掉全部 query string。
- A7-2：历史泄露 Key 已由用户吊销；DEPLOY 记录轮换日期，不写 Key 值。
- B1-1 至 B5-1：保留已实施的活动结束兜底、`.env.example` 默认 off、特藏单集合只重建活跃、联网/限流/PDF 保护、统一前端文案。
- C1-1：接受 FTS5 索引体积与迁移窗口；2 字中文查询使用 `NOT INDEXED` 两段查询兜底，目标 < 200 ms。
- C2-1：无偏好荐书池改为随机起点环取。
- C3-3：`RAG_RERANK_MAX_CANDIDATES` 环境变量可调，默认 8，CPU 可设 4。
- C4-1：历史消息 24k 字符预算；当前问题、附件、RAG、生命周期/画像不计入。
- C5-1/2/3：分析/最新消息提前 commit；lib_data 逐条 rollback；空间导入原子化；特藏三元组先算后换。
- C6-1/2：chromadb 与 OllamaEmbeddings 惰性导入；索引状态页 TTL 缓存并转 `run_rag`。
- C7-1：7 个长任务改后台任务 + 状态查询 + 前端轮询；不同任务可并行，同一任务不可重复触发。
- D1-1：新增 Python `constraints.txt`，不引入 uv。
- D2-1：按 tab 拆分 `SpecialCollectionView.vue`。
- D3-1：语义色文字迁移到 `--color-*-text`；图标/边框/进度条不动。
- D4-1/2/3：英文错误中文化；抽分页 helper；书目卡片馆藏懒加载。
- D5-1：按 `fix/perf/style/docs/feat/update` 分组提交，沿用 `<type>-YYMMDD-<中文摘要>`。

### 技术前提

FTS5 trigram 对少于 3 个字符的查询不生效，而最慢用例 `q=三体` 是 2 个汉字。实施时先验证“FTS5 负责 ≥3 字 + 2 字走 `NOT INDEXED` 两段查询（实测约 155 ms）”的组合；若验证失败，回退为两段查询 + COUNT 缓存，不保留无效索引。

### 工作树与提交

当前工作树已有未提交的性能/卡片/目录改动。实施在现有工作树上追加，不回滚既有改动。提交前必须逐批展示待提交文件与 hunk；同一文件混合改动只暂存本次 hunk，或经用户确认后一并纳入。不得直接 `git add -A`。

## 1. 阶段总览

| 阶段 | 目标 | 验收 |
| --- | --- | --- |
| Phase 1 | 安全、认证、运维基线 | 定向 pytest + ruff |
| Phase 2 | 用户资料可见性 | pytest + 前端 build/verify |
| Phase 3 | 检索与后端性能 | pytest + EXPLAIN + 导入计时 |
| Phase 4 | 事务与写入一致性 | 失败路径测试 |
| Phase 5 | 前端结构治理 | build + verify + 浏览器走查 |
| Phase 6 | 长任务体系 | 并发/重启/409 测试 |
| Phase 7 | 约束、文档、全量验收与提交 | 全部守卫 + 提交检查 |

## 2. Phase 1：安全、认证与运维基线

### 2.1 启动保护与默认口令文档

- `app/config.py` 增加 `ALLOW_INSECURE_DEPLOYMENT`（默认 false）、`ENABLE_API_DOCS`（默认 false）。
- `run.py` 启动前检查绑定地址：非 loopback 且未设置 `ALLOW_INSECURE_DEPLOYMENT=true` 时拒绝启动。
- 启动日志打印默认口令警告。
- README / DEPLOY 顶部说明：默认口令仅限本机/内网演示；公网部署必须改密、禁用种子管理员、补 TLS。
- 测试：`is_loopback_host()`、启动保护放行/拒绝。

### 2.2 令牌吊销

- `User.token_version INTEGER NOT NULL DEFAULT 0`，`_run_migrations` 补列。
- JWT 带 `ver`；校验时与用户当前版本比较；缺失按 0。
- 改密/管理员重置时自增；普通登出不改服务端。
- 测试：旧 token 失效、无 ver 的旧 token 兼容、重置后失效。

### 2.3 审计日志与请求 ID

- 新增 `app/utils/audit.py` 与请求 ID 中间件。
- 审计事件：登录成功/失败、管理员重置密码、角色变更、用户增删改、手动同步/索引/长任务触发与完成、token_version 自增。
- 不记录消息正文、检索词、附件、密码、token、完整 query。
- 测试：审计字段与脱敏；access log 过滤器。

### 2.4 健康检查

- `/health` 保持轻量兼容；`/health/live` 固定 200；`/health/ready` 逐项检查。
- 核心：DB `SELECT 1`、Chroma heartbeat、嵌入模型就绪；各 1 秒超时。
- 外部：DeepSeek `/models`、OPAC 可达性；各 2 秒超时，结果缓存 60 秒。
- 核心失败 503；外部失败 200 + degraded；每项返回状态、耗时、说明。
- `EmbeddingService.is_ready()` 只读，不触发新请求。

### 2.5 API docs 开关

- FastAPI `docs_url/redoc_url/openapi_url` 由 `ENABLE_API_DOCS` 控制，默认关闭。
- `.env.example` 增加 `ENABLE_API_DOCS=false`。

### 2.6 管理员工具门控

- `current_user_role` ContextVar；chat 路由设置/重置。
- `collection_insights`、`space_utilization` 非管理员返回固定提示；role 为 None 保持可用。
- 更新 `@tool` docstring 与 `TOOL_GUIDANCE` 速查表。
- 测试：学生/管理员/无 role 三种路径。

### 2.7 访问日志与 Key 文档

- `StripQueryFilter` 挂到 `uvicorn.access`，只保留 path/method/status/耗时。
- DEPLOY 增加“历史密钥轮换”小节，记录 2026-10-27 已吊销，不写 Key 值。

## 3. Phase 2：用户资料可见性

- `User.profile_visibility`：`public / peers / private`，默认 `peers`。
- `User.show_affiliation`：默认 false。
- `GET /api/v1/memory/profile` 增加 `visibility`。
- `PATCH /api/v1/memory/profile/visibility` 更新设置，非法值 422。
- 非管理员 `/community/readers` 只看 public；撮合结果看 public + peers；private 仅自己与管理员。
- 默认只展示昵称、共享兴趣、相似度；院系/专业仅在 `show_affiliation=true` 时返回。
- 社群聚合对非管理员排除 private，避免人数推断。
- MemoryView 增加可见性下拉与院系/专业开关。
- 测试：默认值、过滤、管理员绕过、保存后刷新保持。

## 4. Phase 3：检索与后端性能

### 4.1 馆藏检索

- 先做临时库验证：FTS5 trigram ≥3 字、2 字 `NOT INDEXED` 两段查询、结果一致性。
- `_run_migrations` 创建 `books_fts` FTS5 外部内容表与三个触发器；`search_index_state` 记录 ready。
- 启动后台任务回填；失败自动回退 LIKE/两段查询。
- `BOOK_SEARCH_FTS_ENABLED` 默认 true，用于回滚。
- ≥3 字走 FTS；<3 字走 `NOT INDEXED` 两段查询；COUNT 同 WHERE；仍 `ORDER BY title`。
- 测试：五字段命中、2 字兜底、触发器、索引未就绪回退、EXPLAIN、计时。

### 4.2 荐书随机池

- 无 WHERE 分支取 `max(id)`，随机起点 + 环绕补齐后 shuffle。
- 测试：不再固定 id 1–40；数量上限不变。

### 4.3 重排候选

- 确认 `RAG_RERANK_MAX_CANDIDATES` 环境变量；补 `.env.example` 与文档，默认 8，CPU 建议 4。

### 4.4 历史字符预算

- `MAX_HISTORY_CHARS=24000`；只统计历史消息，丢弃最早，保留最近用户消息。
- 测试：超长截断、附件/RAG 不受影响。

### 4.5 惰性导入与索引状态缓存

- `chromadb`、`OllamaEmbeddings` 移入首次调用。
- 索引状态扫描加 30 秒 TTL，转 `run_rag`，重建开始/结束清缓存。
- 测试：干净导入不加载 chromadb；状态缓存命中/失效。

## 5. Phase 4：事务与写入一致性

- `analysis_service`：读缓存后先 commit，再 LLM；插入捕获 IntegrityError。
- `latest_news_service`：取完 pending 先 commit；LLM 后按 id 再更新。
- `lib_data_service`：逐条 savepoint，失败 rollback 并继续；嵌入移到批次 commit 后。
- `space_service`：删除与插入同事务，分批 flush 不 commit。
- 特藏三元组：先抽取校验，再事务内替换；失败保留旧图谱。
- 测试：LLM 超时、约束冲突、坏行、插入失败、抽取失败。

## 6. Phase 5：前端结构治理

### 6.1 拆分特藏页

按 `items / graph / curation / tabs` 抽 composable，每步跑 `npm run verify`，保持 DOM、样式、深链不变。

### 6.2 语义色文字迁移

只改文字颜色为 `--color-*-text`；图标、边框、进度条、背景不动。重点页面：LatestNews、ActivityCenter、KnowledgeManage、Space、ChatInput、Memory、Insights。

### 6.3 英文错误中文化

翻译用户可见英文 detail；同步更新断言测试；日志保留英文技术信息。

### 6.4 分页 helper

新增 `app/utils/pagination.py`，替换 8 处 offset/limit；响应形状、上限、默认值不变。

### 6.5 书目卡片馆藏懒加载

`BookResultCards.vue` 用 IntersectionObserver，首屏预取、其余进入视口再查；不支持时回退；卸载断开并忽略在途结果。

## 7. Phase 6：长任务体系

- 新增 `app/services/task_service.py`：内存注册表 + `data/background_tasks.json` 快照；状态 pending/running/done/failed/interrupted；保留最近 100 条；启动时把 running/pending 标为 interrupted。
- 同一 key 单飞，重复触发 409 + 当前 task_id；不同 key 并行。
- `GET /api/v1/admin/tasks/{task_id}` 管理员可查。
- 7 个端点返回 202 + task_id：
  - `POST /special-collections/graph/rebuild`
  - `POST /special-collections/{id}/extract`
  - `POST /special-collections/exhibitions`
  - `POST /activities/refine-batch`
  - `POST /community/recompute`
  - `POST /admin/catalog/highlights/refresh`
  - `POST /activities/import-urls`
- 前端新增 `useBackgroundTask.js`，接入 SpecialCollectionView、ActivityCenterView、CommunityView、AdminSyncView。
- 测试：并行、单飞 409、状态转换、重启 interrupted、端点 < 500 ms 返回。

## 8. Phase 7：约束、文档、验收与提交

### 8.1 constraints.txt

- 从当前 `.venv` 生成 `backend/constraints.txt`，锁定直接依赖与 chromadb/langgraph/torch/transformers/sentence-transformers。
- `start.py` 安装命令改为 `pip install -r requirements.txt -c constraints.txt`。
- DEPLOY/README 说明升级流程。

### 8.2 文档

更新 AGENTS、README、DEPLOY、backend/README、frontend/README；运行 `check_docs.py --fix`。

### 8.3 全量门禁

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check
.venv/Scripts/python.exe -m ruff format --check
.venv/Scripts/python.exe scripts/check_docs.py

cd ../frontend
npm run build
npm run verify
npm run format:check
```

专项：冷启动 import、`q=三体`/`q=文学` EXPLAIN 与计时、任务 202/409/重启、`/health/ready`、访问日志、Memory 可见性、浏览器走查。

### 8.4 提交分组

1. `fix-261027-修复馆藏分析越界与RAG失败提示`
2. `perf-261027-优化同步N+1与图谱统计缓存`
3. `style-261027-统一前端标签与可访问性`
4. `docs-261027-同步认证说明与离线模板`
5. `feat-261027-加固认证与健康检查`
6. `feat-261027-增加用户资料可见性`
7. `perf-261027-优化馆藏检索与冷启动`
8. `fix-261027-修复事务边界与写入原子性`
9. `feat-261027-增加后台任务状态与轮询`
10. `update-261027-拆分特藏页与统一分页`

提交前逐批展示 staged 内容，不直接 `git add -A`。

## 9. 验收标准

| 类别 | 标准 |
| --- | --- |
| 正确性 | 后端全量 pytest 全绿；新增失败路径测试覆盖 token、任务、FTS、事务、可见性 |
| 性能 | 冷启动 < 2.2 s；`q=三体` < 200 ms；`q=文学` 与 ≥3 字 < 200 ms；长任务端点 < 500 ms 返回 |
| 安全 | 非 loopback 默认拒绝启动；`/docs` 默认关闭；access log 无 query；改密后旧 token 401；private 不出现于他人结果 |
| 可观测性 | `/health/ready` 逐项状态；审计日志可检索；任务状态可查询 |
| UI/UX | Memory 可见性可保存；长任务有进度且不可重复触发；懒加载不丢首屏；语义色文字对比度达标 |
| 回归 | `npm run verify` 全过；`check_docs.py` 一致；无临时文件 |

## 10. 风险与回滚

| 变更 | 风险 | 回滚 |
| --- | --- | --- |
| token_version | 旧 token 兼容、迁移幂等 | 代码忽略 ver；列保留 |
| 可见性字段 | 隐私默认值、过滤遗漏 | 回退默认值；列保留 |
| FTS5 | 2 字中文、索引体积、回填失败 | `BOOK_SEARCH_FTS_ENABLED=false`；drop triggers/table |
| 长任务 | 重启、轮询、202 契约 | 恢复同步端点；删除 JSON 快照 |
| 健康检查外部探测 | 外部超时/限流 | 外部检查缓存/开关 |
| 事务边界 | 行为变化、失败路径 | 按提交回退；保留旧数据测试 |
| 前端拆分 | 深链/入口回归 | 分 composable 提交，逐步回退 |
| constraints | 安装失败/平台差异 | 删除 constraints 或回退 start.py |

## 11. 执行状态

| 阶段 | 状态 | 完成日期 | 验证 |
| --- | --- | --- | --- |
| Phase 1 | 已完成 | 2026-10-27 | 全量 1058 passed；ruff、env 契约、安全基线测试 |
| Phase 2 | 已完成 | 2026-10-27 | 全量 1066 passed；可见性定向 103 passed；前端 build/verify |
| Phase 3 | 已完成 | 2026-10-27 | 全量 1073 passed；冷导入 2.098 s；FTS 11 ms / 2 字中位数 179–183 ms；索引约 +137 MB |
| Phase 4 | 已完成 | 2026-10-27 | 事务/Space/特藏/官方内容定向 195 passed |
| Phase 5 | 已完成 | 2026-10-27 | 特藏页 3599→2873 行 + 4 composable；build/verify/format 通过 |
| Phase 6 | 已完成 | 2026-10-27 | 任务注册表 + 8 个长任务端点（含特藏 reindex）；14 个任务测试；真实 202→running→done 冒烟通过 |
| Phase 7 | 已完成 | 2026-10-27 | 后端 1087 passed；ruff/check_docs 通过；前端 build/verify/format 通过；7 组提交完成 |

## 12. 实施结果与提交清单

最终本地验收：

- 后端：`1087 passed, 3 skipped`；`ruff check` 与 `ruff format --check` 通过；`check_docs.py` 计数一致（18 工具 / 134 端点 / 35 表 / 20 router / 34 service / 19 schema / 19 视图 / 21 API 模块 / 64 测试模块 / 1,090 测试）。
- 前端：`npm run build`、`npm run verify`（11 个守卫）、`npm run format:check` 全部通过。
- 性能：冷导入 2.098 s（不再加载 chromadb / langchain_ollama）；`q=计算机` 约 11 ms；`q=三体`/`q=文学` 中位数约 179–183 ms；FTS 索引约 +137 MB。
- 任务链路：管理员登录 → `POST /special-collections/reindex?limit=1` 返回 202 → 轮询 `GET /admin/tasks/{id}` 从 running 到 done，结果字段完整。
- 提交：工作树干净，7 个提交依次为
  1. `63ef3b3` feat-261027-加固认证与健康检查
  2. `3e3b024` perf-261027-优化馆藏检索与冷启动
  3. `d1ff7b7` fix-261027-修复检索越界、错误提示与事务边界
  4. `e66e413` feat-261027-增加用户资料可见性与后台任务
  5. `a74a126` style-261027-统一前端标签与可访问性
  6. `79e3517` update-261027-拆分特藏页与统一分页
  7. `e49f437` docs-261027-同步认证说明、依赖约束与实施方案

残余风险：TLS、默认管理员口令、令牌吊销与审计/健康检查以外的运维加固仍需部署方决策；`activities/{id}/refine` 与 `sync-wechat` 仍为同步端点，未纳入后台任务。

## 13. API 风格治理（2026-10-27 追加）

结论：当前 API 是“资源型 CRUD + 命令型 RPC”的务实混合；不进行全量 REST 迁移，
只做增量治理。

- 新增 `API_STYLE.md`：资源/RPC 边界、方法与状态码、分页、错误、异步任务、新端点模板与检查清单。
- 新增集合查询别名：`GET /api/v1/books`、`GET /api/v1/regulations`、`GET /api/v1/catalog`；
  `/search` 路径保留为兼容别名。
- 新增 `PageOut[T]` 统一分页模型；书目与规章搜索结果增加 `page` / `size` 字段。
- 新增 `tests/test_api_style.py` 验证别名一致性与分页字段。
- 文档计数同步为 137 端点 / 20 schema / 65 测试模块 / 1,093 测试。
- 提交：`54f098a`（feat-261027-增加资源集合查询别名与分页模型）、
  `4b1612f`（docs-261027-制定API风格与端点清单）。

# AI 智慧图书馆系统全量审查报告

> 本文件是 2026-11-06 的**审查时快照**，记录当时的问题与基线。后续修复与验证结果见
> [`2026-11-06-optimization-result.md`](2026-11-06-optimization-result.md)。
> 2026-11-06 清理后，`.workbuddy-ai/` 与 `STYLE-DESIGN.md` 已删除；报告中出现的这两个
> 路径仅代表审查当时的状态。

- 审查日期：2026-11-06
- 审查对象：`D:\03_Workspace\ai-library-ollama` 当前工作树
- 基线：`main` 分支 HEAD `68a1048`，工作树 76 项变更（60 个已跟踪文件修改 + 16 个未跟踪路径）
- 性质：只读审查。未修改源码、配置、依赖、业务数据库或向量库；本次仅新增本报告与 `.workbuddy-ai/review/` 下的审查记录/证据。
- 证据约定：**事实**＝已读代码或已跑命令；**推断**＝有依据但未实测；**未验证**＝未执行或环境不满足。所有问题均给位置与证据，未把静态推断写成实测结论。

---

## 1. 执行摘要

### 1.1 总体结论

当前工作树是**可运行、可回归、可演示**的，且工程化基础明显高于一般课程/比赛项目：

- 8 项门禁全部通过：后端 `pytest` 1157 passed / 3 skipped / 1160 collected，`ruff check`、`ruff format --check`、`check_docs` 通过；前端 `npm run verify`（12 个守卫）、`npm run build`、`npm run format:check` 通过。
- 架构与文档主计数一致：21 个路由模块、140 个端点、35 张 ORM 表、35 个顶层服务、28 个工具、19 个页面、3 个 Chroma collection、68 个测试模块。
- 关键工程约束已落地：FTS5 两段检索、登录双桶限流、JWT `token_version`、SSRF 三层防护、HTML 白名单清洗、归档可见性、后台任务注册表、检查点清理、北京时间统一。

**但当前版本适合本机/隔离内网演示，不建议按现状直接公开生产。** 本次没有发现当前工作树运行即失败的 P0 代码缺陷；唯一 P0 是**发布物完整性**：若干被已跟踪代码引用的新功能文件仍未纳入 Git。另有 4 项条件性 P1：启动失败挂死、官网同步跨嵌入持写锁、同步 LLM 无超时/无隔离执行器、REST 馆藏检索不拆多关键词。其余主要是 P2 的数据一致性/并发/性能风险与 P3 的文档、可维护性、打磨项。

### 1.2 最重要的 10 条结论

| # | 级别 | 结论 | 位置/证据 | 影响 |
|---|---|---|---|---|
| 1 | P0（条件性） | 馆藏布局/主题新功能文件未跟踪；只提交已跟踪改动会导致后端 import、前端 build 失败 | `git status --porcelain`；`main.py:34/218` 引用 `layout`；`App.vue` 引用 `useThemeMode`；`router/index.js` 引用 `LibraryLayoutView.vue` | 干净检出/按跟踪文件发布直接失败；当前工作树因文件实际存在而门禁全绿 |
| 2 | P1 | `run.py` 只等待 SIGINT 的 `stop_event`；uvicorn 因端口占用/lifespan 失败自行返回时进程永久挂起 | `backend/run.py:74-80` | 服务未监听但进程存活，健康检查/编排长期误判 |
| 3 | P1 | 官网同步新建条目的 `INSERT` 未提交就调用 Ollama 嵌入，SQLite 写锁跨最长 120 秒网络调用 | `official_content_service.py:311-322`、`:355-364`、`:247-272` | 启动同步期间对话/登录等写入等锁 15 秒后失败（仅 `ONLINE_DATA_MODE=on`） |
| 4 | P1 | 同步 LLM 客户端未设 timeout，`_call_llm` 重试放大，且占用默认线程池 | `document_service.py:195-215`、`:254-285` | AI 解读/推广/活动整理/PDF 整理可长时间不返回，线程耗尽后连带 bcrypt/PDF 解析排队 |
| 5 | P1 | REST 馆藏检索不按空格拆词，多关键词整串 LIKE；`q=三体 黑暗森林` 返回 0 条 | `book_search_service.py:194-228`；对照 `tools/book_search.py:170-176` | 核心检索页最常见的中文多关键词输入得到空结果，与对话工具行为不一致 |
| 6 | P2 | 长读事务跨嵌入/LLM 后写入，WAL 下可能 `SQLITE_BUSY_SNAPSHOT` | `knowledge.py:675-698`、`regulations.py:317-347`、`special_collection_service.py:2115-2188` 等 | 索引重建/策展/推广任务随机失败，向量与 `is_vectorized` 短暂不一致 |
| 7 | P2 | 权限/契约不一致：知识详情游客可读、活动 REST 需登录但工具游客可读、在线目录限流始终按 IP、`/health/ready` 泄露内部异常 | `knowledge.py:134-144`、`activities.py:69-99` 与 `tools/activity.py:82-92`、`catalog.py:94/163/179`、`health.py:42-118` | 信息暴露、同一数据两套权限、校园 NAT 下 429 |
| 8 | P2 | 数据一致性：PDF 处理重启后永久 `processing`；归档/删除特藏与已发布展览不一致 | `knowledge.py:314-337`；`special_collection.py:398-446/795-855` | 管理端死状态；已归档内容继续公开、展线静默缺项 |
| 9 | P2（性能） | CPU 重排、图谱统计冷缓存、空间多聚合、管理端 COUNT、2 字检索是主要热点 | 见 §5.5 | RAG 单次检索/首屏/空间页/管理搜索有明显可优化空间 |
| 10 | P2/P3（前端） | 无功能阻断；主要风险是两个巨型 SFC（2936/1856 行）、DH/布局硬编码颜色、移动端抽屉与表格适配 | `SpecialCollectionView.vue`、`AdminDashboard.vue`；`ChatView.vue:529-537`；`LibraryLayoutView.vue` | 可维护性/一致性/窄屏体验；历史 3 个 P1 已修复 |

### 1.3 建议的下一步

1. **发布前（P0）**：把 §5.2 列出的 13 个产品相关未跟踪路径全部纳入版本控制；在干净 clone 上重跑 `pytest` 与 `npm run build`。
2. **试点前（P1）**：修复 `run.py` 退出语义、官网同步事务边界、LLM 超时/执行器隔离、多关键词检索。
3. **下一迭代（P2）**：批量索引事务边界、PDF 状态回收、展览/归档一致性、健康检查脱敏、限流身份、测试 checkpoint 隔离、Chroma 写锁、重排线程池。
4. **持续（P3）**：文档漂移、巨型 SFC 拆分、硬编码颜色令牌化、移动端走查、可观测性指标。

---

## 2. 审查范围、方法与限制

### 2.1 范围

- 文档：`README.md`、`AGENTS.md`、`backend/README.md`、`frontend/README.md`、`API_STYLE.md`、`DEPLOY.md`、`DESIGN.md`、`OPAC_API.md`、`docs/archive/`（审查时存在，后已按清理要求删除）。
- 后端：`backend/app` 全部入口、21 个路由、核心服务、28 个工具、提示词、数据库/向量库/认证/限流。
- 前端：`frontend/src` 19 个页面、29 个组件、10 个 composable、5 个 store、22 个 API 模块、路由/样式/构建。
- 运行：后端全量 pytest、ruff、check_docs；前端 verify/build/format；只读 SQL、ASGI 进程内只读 API 延迟、构建产物分析。

### 2.2 方法

- 文档与代码交叉核对：计数、端点、权限、配置、启动命令。
- 静态审查：事务、并发、权限、错误路径、SSE 帧、前端状态与可访问性。
- 只读测量：SQLite `mode=ro` 查询与 `EXPLAIN QUERY PLAN`；生产库只读副本 + `httpx.ASGITransport`；不启动 uvicorn。
- 门禁：在测试隔离库上跑全量 pytest；前端构建写 `frontend/dist`（被 gitignore）。

### 2.3 限制与未验证项

本次**没有**启动 8000/5173 做浏览器/SSE/移动端实测，**没有**调用真实 DeepSeek/Ollama/OPAC/微信/搜索 Provider，**没有**做并发压测、`pip-audit`/`npm audit`、Chroma 运行层对账、干净 clone 构建、HEAD 与工作树的严格对比。3 个 skipped 用例的 nodeid/原因未记录（需 `-rs` 重跑）。因此：

- 所有代码路径结论是静态事实；其运行时频率/严重度大多未复现。
- 前端页面记分卡与响应式矩阵是静态审查；暗色主题、窄屏、浏览器渲染均未实测。
- 性能数字是特定机器/特定口径的基线，不能直接外推为生产 SLA。
- 未验证项在 §10 单列，不与已验证事实混写。

---

## 3. 项目实现路径

### 3.1 系统形态

单进程 FastAPI + LangGraph ReAct Agent + Vue 3 SPA：

- **前端**：Vue 3 + Vite + Pinia + Vue Router；对话页用原生 `fetch` + `ReadableStream` 处理 SSE，其余页面 Axios。
- **后端**：FastAPI → 服务层 → `langchain.agents.create_agent` 编译的 Agent 图 → 28 个工具 + DeepSeek/Ollama 对话模型 + Chroma RAG。
- **存储**：SQLite（35 张 ORM 表，唯一支持的数据库）+ ChromaDB（3 个 collection：`knowledge_entries`、`regulations`、`special_collections`）+ `checkpoints.db`（LangGraph AsyncSqliteSaver）+ `background_tasks.json`。
- **模型**：对话默认 DeepSeek `deepseek-flash`（可切 Ollama `qwen3.5:4b`）；嵌入固定 Ollama `bge-m3`；重排本地 `BAAI/bge-reranker-v2-m3`（CPU/GPU 可配）。
- **部署**：本机/内网单机原生部署；单进程是硬前提（内存限流、任务注册表、附件暂存、兴趣图谱快照、布局缓存、Chroma PersistentClient、SQLite 单写者均按单进程设计）。

### 3.2 分层架构

```mermaid
flowchart LR
  B[浏览器 Vue 3 SPA] -->|Axios REST| R[FastAPI 21 路由 / 140 端点]
  B -->|fetch + SSE| C[/POST /api/v1/chat/messages/]
  C --> A[LangGraph ReAct Agent<br/>按人格/思考模式编译]
  A --> T[28 个工具]
  R --> S[35 个顶层服务]
  T --> S
  S --> DB[(SQLite library.db<br/>35 张 ORM 表)]
  S --> V[(ChromaDB 3 个 collection)]
  A --> CK[(checkpoints.db)]
  A --> M[(user_memory_entries)]
  S --> X[外部 HTTP<br/>DeepSeek / OPAC / 官网 / 搜索 / 微信]
  S --> O[Ollama bge-m3 嵌入]
  S --> RR[本地 CrossEncoder 重排]
  R --> L[(resources/library_layout.json)]
```

### 3.3 启动与初始化

`start.py` 五步：环境检查 → 后端依赖 → 前端依赖 → 数据（`seed_data.py` / `init_demo.py`）→ 启动前后端。实际实现与 README 有一处差异：`start.py` **只检查** Ollama `bge-m3` 是否存在并告警，**不会主动拉取模型**（D-14）。

FastAPI `lifespan` 顺序：

1. `assert_safe_bind`：非 loopback 且未放行 → 启动失败。
2. `ensure_directories`。
3. `task_service.mark_interrupted()`：遗留 pending/running 任务标 interrupted。
4. `asyncio.gather(init_database(), init_chromadb)`：**阻塞**，未捕获异常；失败即启动失败。
5. `mark_interrupted_runs`：同步运行记录收尾。
6. `ToolRegistry.initialize_defaults()`。
7. 后台启动：重排预热、嵌入/对话运行时预热、FTS 重建、在线数据三循环；失败只告警/降级。

> 事实：第 4 步是唯一会因依赖损坏直接阻断启动的路径；重排/嵌入/对话/在线同步均为后台可降级。这与“离线仍可浏览”的设计目标基本一致，但也意味着 Chroma 目录损坏不能像重排那样降级。

### 3.4 核心请求流

| 链路 | 入口 | 路由/服务 | 存储/输出 | 关键点 |
|---|---|---|---|---|
| 对话 SSE | `POST /api/v1/chat/messages` | `chat.py` → `AgentService.run_stream` → LLM/工具/RAG | `chat_sessions`/`chat_messages`、`checkpoints.db`、记忆表；SSE 帧 | 登录/游客都清 checkpoint；`cards/sources/title` 必须早于 `done`；零产出不落库；断连 `_settle_turn(partial)` |
| 馆藏检索 | `GET /api/v1/books` | `books.py` → `book_search_service.search_page` | `books`、`locations`、`books_fts` | ≥3 字 FTS5 trigram；<3 字或 FTS 失败走 `NOT INDEXED` 窗口扫描；两条路径均 `ORDER BY title` |
| 特藏数字人文 | `/api/v1/special-collections/*` | `special_collection.py` → `special_collection_service` | 特藏表 + `knowledge_triples` + `special_collections` Chroma | 独立 collection；语义命中先 `filter_active_hits`；图谱 SQL 下推、默认 300/上限 1000；策展默认 draft |
| 空间/馆藏分析 | `/api/v1/space/*`、`/insights/*`、`/analysis/*` | `space_service`、`collection_insight_service`、`analysis_service` | 空间五表、`space_insights`、`collection_insights`、`ai_analyses` | 数字来自 SQL；AI 只写解读；GET 只读、`refresh=true` 不落库、POST 落库；AI 解读有 6/10min 限流 |
| 官网同步/最新消息/热门榜 | 启动循环 + `/admin/sync` | `latest_news_service`、`catalog_highlight_service`、`official_content_service` | `latest_news`、`catalog_highlights`、`sync_runs`/`latest_news_sync_runs`、知识/规章/阅读文章 | `ONLINE_DATA_MODE=on` 才启动；DB `sync_settings` 覆盖 env；手动触发 202 + 409 单飞 |
| 馆藏布局 | `/api/v1/layout/*` | `layout.py` → `layout_service` | `resources/library_layout.json` + `books` | JSON 是唯一事实源；索书号→分类号（两位优先）→楼层/区间→可选 OPAC 精确架号；统计永久缓存无失效 |
| 认证/权限 | `/api/v1/auth/login`、各端点 `Depends` | `auth.py`、`utils/auth.py`、`rate_limit.py`、`audit.py` | `users`、结构化审计日志 | OAuth2 表单、bcrypt 下放线程、JWT `ver`、`get_optional_user` 坏 token 401、游客/账号/限流分桶 |

### 3.5 页面-模块映射（摘要）

19 个页面：`/chat`、`/latest-news`、`/sources/:collection/:id`、`/knowledge`、`/books`、`/books/detail/:id`、`/borrowing`、`/memory`、`/regulations`、`/admin/sync`、`/admin`、`/community`、`/special`、`/special/exhibition/:id`、`/special/scholar/:id`、`/insights`、`/layout`、`/space`、`/activities`。另有 4 条不渲染页面的重定向记录（`/login`、`/`、`/reading-activities`、catch-all）。页面可见性实测为游客 11 / 学生 15 / 管理员 19；README 的 7/12/19 已过期（D-11）。

完整映射（页面 → 组件/store → API 模块 → 后端 router/service → 表/collection → 权限）见 `.workbuddy-ai/review/01-implementation-path.md` 附录 D。

### 3.6 配置矩阵（关键项）

| 配置 | 默认 | 作用 | 优先级 |
|---|---|---|---|
| `ONLINE_DATA_MODE` | `off` | 进程级在线数据总开关；强制关闭 OPAC/搜索/Fetch/微信/热门榜/最新消息/官网同步 | 最高 |
| `LLM_PROVIDER` | `deepseek` | `deepseek`/`ollama`；**不受** `ONLINE_DATA_MODE` 控制 | 独立 |
| `REFINE_PROVIDER` | `deepseek` | 文档精炼；完全离线需显式改 `ollama` | 独立 |
| `BOOK_DATA_SOURCE` | `db`（on 默认 online） | 本地馆藏/在线 OPAC | 被总开关覆盖 |
| `SEARCH_PROVIDER` | `bocha`（off 强制 none） | 联网搜索 Provider | 被总开关覆盖 |
| `DEEPSEEK_FETCH_ENABLED` | `1`（off 强制关） | `fetch_web_page` | 被总开关覆盖 |
| `WECHAT_SYNC_PROVIDER` | `none` | 公众号 API | 被总开关覆盖 |
| `CATALOG_HIGHLIGHTS_SYNC_*` | 开 / 6h | 热门榜与书单快照 | 被总开关覆盖；DB 可覆盖 |
| `LATEST_NEWS_SYNC_*` | 开 / 1h | 官网三栏目 | 被总开关覆盖；DB 可覆盖 |
| `OFFICIAL_CONTENT_SYNC_*` | 开 / 24h | 服务指南/规章/阅读活动 | 被总开关覆盖；DB 可覆盖 |
| `ENABLE_API_DOCS` | `false` | `/docs`、`/redoc`、`/openapi.json` | 独立 |
| `ALLOW_INSECURE_DEPLOYMENT` | `false` | 非 loopback 绑定放行 | 启动检查 |

### 3.7 文档一致性

聚合计数与代码一致；明细层有 15 处漂移（0 P0、0 P1、3 P2、12 P3）。其中 `/layout` 一次新增造成路由/导航/组件/图标/权限矩阵多处计数漂移，说明 `check_docs.py` 的检查面（10 个指标）覆盖不到路由记录、组件、侧栏、权限页面。完整清单见附录 A。

---

## 4. 当前验证基线

### 4.1 门禁结果（全部通过）

| # | 检查 | 命令 | 结果 | 耗时 |
|---|---|---|---|---|
| 1 | 后端全量测试 | `cd backend && .venv/Scripts/python.exe -m pytest -q --durations=20` | 1157 passed, 3 skipped, 2 warnings | 137.33 s |
| 2 | 后端 lint | `ruff check app tests` | All checks passed | 0.138 s |
| 3 | 后端格式 | `ruff format --check app tests` | 218 files already formatted | 0.124 s |
| 4 | 文档计数 | `scripts/check_docs.py` | 10 项计数全部一致 | 7.711 s |
| 5 | 前端守卫 | `npm run verify` | 12 个脚本全过 | 14.438 s |
| 6 | 前端构建 | `npm run build` | 4864 modules，exit 0 | Vite 946 ms / 墙钟 1.813 s |
| 7 | 前端格式 | `npm run format:check` | 392 files 全部符合 Prettier | < 1 s |
| 8 | 干净进程 import | `python -c "import app.main"` ×3 | 2.642 / 2.555 / 2.540 s | — |

- **无门禁失败。** 2 条 warning：chromadb 第三方弃用告警；pytest 与 `check_docs` 并发导致 `.pytest_cache` 告警（推断，未串行复现）。
- 3 个 skipped 的 nodeid/原因未记录；源码存在多处条件 skip，需 `-rs` 重跑补齐。
- 未执行 `python start.py --check` 单命令，但 7 个组成步骤已分别执行。

### 4.2 关键性能基线

**import**：2.54–2.64 s；`chromadb`/`langchain_ollama` 保持惰性加载。累计耗时主要来自 `app.routers.chat` 733 ms、`llm_factory` 411 ms、`langsmith` 301 ms、`openpyxl` 272 ms。

**API（ASGI 进程内 + 生产库只读副本，n=7，2 次运行）**：

| 端点 | 中位数 | 范围 | 备注 |
|---|---|---|---|
| `/api/v1/health` | 0.34–0.36 ms | 0.33–0.47 ms | 轻量 |
| `/api/v1/books?q=计算机&size=20` | 29.0–34.4 ms | 28.1–40.4 ms | FTS |
| `/api/v1/books?q=三体&size=20` | 350.2–394.0 ms | 310.5–412.0 ms | 2 字全表扫描；同连接热态约 175 ms |
| `/api/v1/catalog/highlights?limit=8` | 19.2–20.8 ms | 17.6–24.2 ms | 快照 |
| `/api/v1/special-collections/search` | 68.1–70.0 ms | 63.0–76.5 ms | total 210 |
| `/api/v1/layout/floors` | 0.74–0.76 ms | 0.72–2.53 ms | 静态 JSON |
| `/api/v1/activities?page=1&size=20` | 9.6–10.0 ms | 8.7–12.8 ms | student1 |

> 口径提醒：AGENTS 的“FTS 11 ms / 2 字 180 ms”只对应“复用同一连接的热态”；真实端点每请求新建 SQLite 连接，FTS 约 29–34 ms、2 字约 350–394 ms。引用时不要混用。

**构建（98 文件）**：4,480.1 KiB raw（4.38 MiB）/ 1,558.4 KiB gzip（1.52 MiB）。Top chunk：

| chunk | raw | gzip | 说明 |
|---|---|---|---|
| `GraphCanvas` | 1,390.42 KiB | 399.64 KiB | 特藏图谱 tab，G6，异步 |
| `echarts` | 648.22 KiB | 218.79 KiB | 已按需注册 5 类图 + 组件，非全量包 |
| `LibraryLayoutView` | 596.65 KiB | 151.82 KiB | `/layout`，three.js，路由懒加载 |
| `index` | 306.87 KiB | 93.35 KiB | 应用入口 |
| `DataTable` | 288.86 KiB | 81.17 KiB | 管理端 Naive UI 表格 |
| `MarkdownContent` | 181.88 KiB | 71.69 KiB | markdown-it + highlight.js |
| 字体 woff2 ×12 | 295.6 KiB | — | 自托管 |

**SQL 基线**：库 642,592,768 B（612.8 MiB）；`books` 453,255；`knowledge_triples` 382,231；特藏 10,497；空间五表 290,221；`collection_insights` 18；`knowledge_entries` 18；`regulations` 16；`activities` 3；`reading_articles` 296；`latest_news` 42；`users` 63。FTS 查询走 `books_fts` 虚拟表；2 字路径为全表扫描 + 临时 B-tree；图谱统计走 `ix_knowledge_triples_item_id`。

### 4.3 隔离结论

- `backend/data/library.db`、`chroma_db`、`uploads` 的 mtime 未变；`frontend/dist` 为允许重建；测试临时库已清理。
- **发现隔离缺口**：`app/config.py:73` 的 `CHECKPOINT_DB_PATH` 固定指向生产 `backend/data/checkpoints.db`，`tests/conftest.py` 未覆盖；测试期间该文件 mtime 变化（内容仍为 0 行）。机制经 `chat.py:652 → AgentService.clear_session_state → CheckpointService.get_saver` 确认。风险等级低（本次未写入对话行），但违反“测试不碰生产数据”的边界，建议 P2 修复。

---

## 5. 后端与 Agent/RAG/模型服务审查

### 5.1 总体判断

后端工程化基础扎实：唯一入口约束、FTS5 两段检索、登录双桶限流、JWT `token_version`、SSRF 三层防护、HTML 白名单清洗、归档可见性、后台任务注册表均已落地。本次 `ruff check app` 无输出，抽测 4 个测试模块 64 个用例全部通过；全量测试由 WS3 跑完，1157 passed。

当前版本适合本机/隔离内网演示；公开生产前必须先处理 §5.2 的 P0/P1 与 §5.3 的并发/数据一致性风险。

### 5.2 P0/P1 问题

| ID | 级别 | 问题 | 位置 | 证据 | 影响 | 建议 | 工作量 |
|---|---|---|---|---|---|---|---|
| R-01 | P0（条件性） | 新功能文件未跟踪，已跟踪代码依赖它们 | `git status`；`main.py:34/218`；`App.vue`；`router/index.js:146-148` | 13 个产品相关路径仍是 `??`：`STYLE-DESIGN.md`、`backend/app/routers/layout.py`、`schemas/layout.py`、`services/layout_service.py`、`resources/library_layout.json`、`tests/test_layout.py`、`frontend/scripts/verify_layout_geometry.mjs`、`api/layout.js`、`ThemeToggle.vue`、`components/layout-map/`、`useThemeMode.js`、`chartTheme.js`、`LibraryLayoutView.vue` | 只提交已跟踪改动 → 后端 import / 前端 build 失败；当前工作树因文件存在而全绿 | 发布前全部 `git add`；加提交前检查：已跟踪代码引用的文件必须被跟踪 | S |
| B-02 | P1 | 启动失败时进程永久挂起 | `backend/run.py:74-80` | `serve_task = create_task(server.serve())` 后只 `await stop_event.wait()`；`stop_event` 只在 SIGINT 处理器里 set | uvicorn 因端口占用/lifespan 失败返回时，进程不退出，健康检查长期误判 | `asyncio.wait({serve_task, stop_event.wait()}, FIRST_COMPLETED)`；serve 先完成时回收并以非零退出 | S |
| B-03 | P1 | 官网同步在写事务内做嵌入 | `official_content_service.py:311-322`、`:355-364`、`:247-272` | 新建条目 `add` + `flush()` 后调用 `_index_knowledge/_index_regulation`，嵌入在线程中执行，最后才 `commit()` | SQLite 写锁跨最长 120 秒网络调用；启动同步期间业务写入等锁 15 秒后 `database is locked`（仅 online） | 先 `commit` 拿 id，事务外嵌入，再用短事务回写 `is_vectorized` | S |
| B-04 | P1 | 同步 LLM 无超时、重试放大、占用默认执行器 | `document_service.py:195-215`、`:254-285`；调用点 `analysis_service.py:260`、`promotion_service.py`、`activity_service.py:663`、`knowledge.py:449` | `OpenAI(...)` 未传 timeout；`_call_llm` 重试 `LLM_RETRY_COUNT+1` 次、每次 sleep 1s；调用方用 `asyncio.to_thread` | AI 解读/推广/活动整理/PDF 整理长时间占用线程；可耗尽默认线程池，连带 bcrypt 登录/PDF 解析排队 | 显式 timeout（连接/读/总）、限制重试；独立有界执行器；总预算 + 503/可重试错误 | M |
| B-10 | P1（由 P2 上调） | REST 馆藏检索不拆空格关键词 | `book_search_service.py:194-228`；对照 `tools/book_search.py:170-176` | 只读 SQL：`q=三体` 18 条；`q=三体 黑暗森林` 0 条；`q=黑暗森林` 3 条；工具用 `keyword_conditions` 可命中 | 核心检索页最常见的中文多关键词输入得到空结果，与对话工具不一致 | `search_page` 复用拆词条件（跨 title/author/isbn/call_no/marc_no，AND），保留 FTS 短语语义；补用例 | M |

### 5.3 P2 问题（按类别）

| ID | 类别 | 问题 | 位置 | 影响 | 建议 | 工作量 |
|---|---|---|---|---|---|---|
| B-05 | 并发/事务 | 长读事务跨嵌入/LLM 后写入，WAL 下可能 `SQLITE_BUSY_SNAPSHOT` | `knowledge.py:675-698`、`regulations.py:317-347`、`index_admin_service.py:511-533`、`special_collection_service.py:262-293/2115-2188`、`promotion_service.py:116-163` | 索引重建/策展/推广任务随机失败；向量与 `is_vectorized` 短暂不一致 | 读阶段结束后 commit/rollback，外部调用后再开短事务；批量分小块 | M |
| B-06 | 失败恢复 | PDF 处理进程重启后永久 `processing` | `knowledge.py:314-337`；`main.py:132-141` 无状态回收 | 管理端死行；文件/占位条无法自动恢复 | 启动时把 `processing` 标 `failed` 并写原因；清理策略 | S |
| B-07 | 数据一致性 | 归档/删除特藏与已发布展览不一致 | `special_collection.py:398-446/795-855`；`models.py:510-531` | 归档条目仍出现在展览详情；删除后展项 `item_id` 置空 | 归档/删除前检查已发布展览；详情过滤归档 item；删除引用保护 | M |
| B-08 | 安全 | `/health/ready` 匿名返回内部异常文本 | `health.py:42-118` | 泄露 DB/Chroma 路径、上游主机名、连接错误 | 对外只给固定错误类别；详情写日志/request_id | S |
| B-09 | 契约 | 在线目录限流对所有登录用户按 IP | `catalog.py:94/163/179` | 校园 NAT/代理下共享 120/10min 配额，正常检索 429 | 传 `current_user`（游客仍按 IP）或独立桶 | S |
| B-11 | 权限 | 活动 REST 需登录，但对话工具游客可读；列表/详情也不对称 | `activities.py:69-99`；`tools/activity.py:82-92` | 同一数据两套权限；游客可绕过“活动需登录”产品约定 | 产品确认：工具检查登录，或 REST 改 optional 并同步文档/测试 | S |
| B-12 | API 风格 | 高耗时 AI/同步端点仍在请求线程内同步等待 | `knowledge.py:661-716`、`regulations.py:307-354`、`latest_news.py:87-94`、`activities.py:232-256/294-321` | 网关/浏览器超时与服务端继续执行不一致；无法查询/取消 | 迁移到 `task_service`（至少知识/规章/公众号同步）；单条 refine 加超时与进度 | M |
| B-13 | 检索质量 | 荐书分类别名仍映射旧英文分类，导入馆藏无法命中 | `tools/book_recommend.py:22-47/92-116`；实际分类为中文 29 类 | “推荐文学/科幻”无法按分类取样 | 别名映射到中图法前缀/中文标签；保留种子兼容；补用例 | S |
| B-14 | 安全/契约 | 知识库详情对游客开放 | `knowledge.py:49-60` 列表需登录，`:134-144` 详情 optional | 游客可枚举 id 读取管理员上传全文 | 明确可见性策略；详情加同一策略或公开只读白名单 | S/M |
| B-15 | 测试隔离 | checkpoint 与 uploads 未隔离 | `config.py:73-74`；`tests/conftest.py:42-47` | 测试可能清理/污染生产会话状态 | 增加 `CHECKPOINT_DB_PATH`/`UPLOAD_DIR` 环境变量覆盖，conftest 指向 `.pytest/p<pid>` | S |
| B-16 | 并发 | Chroma 写入缺少跨入口全局互斥 | `rag_service.py:207-335`；单条/批量/特藏写入口 | 并发写同一 collection 可能触发 metadata segment 错误 | RAGService 写路径加进程级/按 collection 锁；legacy 入口复用任务单飞 | M |
| B-17 | 性能 | RAG 专用执行器仅 4 线程，CPU 重排长尾 | `utils/executors.py:12`；`reranker_service.py:176-198`；`config.py:277-305` | 并发检索 >2–3 QPS 排队；Ollama 挂起可占满 4 线程 120s | 重排/嵌入分池；查询嵌入短超时；候选数/开关可调；队列上限与快速失败 | M |
| B-18 | 可观测性 | request_id 未进入普通日志，缺少指标 | `middleware.py:31-47`；`logging_utils.py` | 无法按请求关联日志；无法量化性能修复 | 日志 filter 注入 request_id；最小指标集（延迟/LLM/RAG/队列/DB busy） | M |
| B-19 | 资源 | 知识库 PDF 上传无页数上限 | `knowledge.py:405`；`document_service.py:310-315` | 超大 PDF 长时间占用线程 | 与附件一致加 `max_pages`；开始前快速拒绝 | S |
| B-20 | 契约 | 向量化失败时状态码不一致 | `knowledge.py:165-182/207-223`、`regulations.py:307-354`、`knowledge.py:700-707` | 创建 201 + `is_vectorized=false`、规章 200、知识全失败 503 | 统一契约：部分成功 200 + failed 计数；全失败非 2xx | S |

### 5.4 P3 问题（摘要）

- B-21 管理端图书创建/更新的 FK/唯一约束错误变成 500（`admin.py:232-270`）。
- B-22 还书只统计 `borrowed`，遗漏 `overdue`（`admin.py:485-513`）。
- B-23 任务表 `_trim` 跳过活动任务后不再补偿，任务表可超过上限（`task_service.py:193-201`）。
- B-24 工具注册表重复注册 `search_latest_news`（`registry.py:78/94`）。
- B-25 `AnalysisOut.provider` 生成后为空（`analysis_service.py:161-168/226-310`）。
- B-26 布局统计永久缓存无失效；跨层定位 `blocks` 不随楼层切换（`layout.py:28/57-89`、`layout_service.py:156-164`）。
- B-27 死代码（`special_collection_service.py:649`、`reader_profile_service.py:390-406`、`search/base.py:27-41` 等）。
- B-28 注释漂移（`layout.py:28` “453 万行”、`models.py:670/688` 行数、`attachment_service.py:7-9` “依赖锁定”）。
- B-29 馆藏检索 `ORDER BY title` 无 id 次序，深分页同名书可能重复/遗漏（`book_search_service.py:116/163-164`）。
- B-30 `/health/ready` 把嵌入当核心依赖，Ollama 未就绪时整站 503（`health.py:27/152-158`）。
- B-31 社区读者列表返回登录用户名；审计只覆盖登录/用户/密码，不覆盖内容管理写操作（`community.py:30-42/190-209`、`interest_graph_service.py:126-135`）。

### 5.5 性能热点 Top 10

| # | 热点 | 现状证据 | 预期收益 | 优化方向 | 风险 |
|---|---|---|---|---|---|
| 1 | 官网同步跨嵌入持写锁 | 代码路径确定；嵌入超时 120s | 消除启动/同步期间全站写阻塞 | 提交后再嵌入；短事务回写 | 低 |
| 2 | 同步 LLM 无超时/重试放大 | 无显式 timeout；最多 3 次 | 请求上限可控，避免线程耗尽 | 显式 timeout、独立执行器、总预算 | 低-中 |
| 3 | 批量索引/策展读快照跨外部调用 | 代码路径；WAL 语义 | 降低 `SQLITE_BUSY_SNAPSHOT` 任务失败 | 读后 commit，分小批 | 低 |
| 4 | CPU 重排约 1.4s/8 候选 | 配置注释实测；RAG 池 4 线程 | 4 候选约 0.7s；GPU 约 0.1s | GPU/小模型/减候选/关重排降级 | 中（质量） |
| 5 | 图谱统计冷缓存 | 只读实测 0.6–0.8s；30s 缓存 | 缓存命中约 1ms | 复用 stats 缓存；按需统计 | 低 |
| 6 | 空间看板多聚合无缓存 | 单次多聚合约 300–400ms | 每页省 200–400ms | 60s 进程内快照；合并聚合 | 低 |
| 7 | 管理端图书搜索 COUNT | `%q%` 跨 5 列 COUNT 约 370ms | 搜索响应减半 | FTS5 / 缓存 count / 共用拆词 | 低 |
| 8 | 在线 OPAC 详情/馆藏串行 | detail 1–2 请求 + 建议 2 请求 | 降低对话工具 P95 | 共享 AsyncClient；并行 + 总预算；缓存 | 中（外部） |
| 9 | 最新消息同步串行抓文章 | 单 client 25s；逐条抓取 | 同步时长下降，减少 WAL 长大 | 有界并发 4–6 + 读后释放事务 | 中（源站压力） |
| 10 | 布局统计首次全表扫描 | 约 170ms；之后永久缓存 | 首次可接受，但数据变更后长期错误 | 启动预热 + 导入后失效 + TTL | 低 |

补充：2 字中文检索端点约 350–394ms（同连接热态约 175ms）；FTS 约 29–34ms；空关键词浏览 count 2ms、深分页 25ms，均不是瓶颈。**未复测**：真实 GPU/CPU 重排、在线 OPAC、并发压力、Chroma 写入。

### 5.6 安全端点矩阵（摘要）

| 端点/能力 | 认证/授权 | 限流 | 主要缺口 |
|---|---|---|---|
| `POST /chat/messages` | 游客可用；登录校验 token_version | 游客 IP 20/10min；用户 60/10min | 无 SSE 心跳；附件/提示注入面；检查点失败可重复历史 |
| `POST /chat/attachments` | 游客可用 | 与 chat 共用桶 | 10MB、后缀白名单、PDF 200 页、DOCX 20MB 解压上限、owner 绑定 |
| `/knowledge/*` 上传/导入/重建 | 全部 admin | 仅 PDF refine 有 ADMIN_AI_LIMIT | PDF 无页数上限；reindex-all/import-wechat 同步长任务；错误文本含异常；详情公开（B-14） |
| `/admin/*` | admin | 多数无；AI 操作有 | 图书 FK/唯一约束 500；内容操作无审计；索引/同步任务无请求级限流 |
| `/special-collections/*` 写 | admin | 部分 ADMIN_AI_LIMIT | 归档/展览一致性；删除 SET NULL；create/import 同步嵌入；Chroma 并发写 |
| `/special-collections/graph|semantic|search` | 公开 optional | READ_LIMIT 120/10min/IP | 统计冷缓存；`include_content` 可放大响应；`q/subject/keyword` 长度未限 |
| `/activities/*` | 读登录，写 admin | 仅部分 AI/refine | 工具对游客开放（B-11）；sync-wechat 同步长任务 |
| `/latest-news/*` | 公开读已发布，admin 写/同步 | READ/ADMIN_AI_LIMIT | 遗留 `POST /sync` 同步长任务；同步读事务跨网络 |
| `/analysis/*` | space=admin，reader=本人 | ANALYSIS_LIMIT 6/10min | 无 LLM 超时（B-04）；provider 字段空 |
| `/catalog/*` | 公开 | READ_LIMIT 但身份固定 None | 登录用户共享 IP 桶（B-09）；每请求新建客户端 |
| `/space/*` | 登录 | 无 | 多聚合无缓存/限流，可被反复触发 |
| `/layout/*` | 公开 | 无 | `/stats` 无失效/限流 |
| `/health/ready` | 公开 | 无 | 泄露异常文本（B-08）；嵌入作为核心 503（B-30） |
| `/memory/*` | 本人 | 无 | 反馈 `book_title` 无长度限制；reset 无审计 |
| `/community/*` | 登录；graph/recompute admin | 无 | 公开读者列表含 username（B-31）；无分页 |
| `/auth/login` | 公开 | IP+账号+用户名三桶 | 默认弱口令（演示）；无自助改密/刷新令牌；JWT 7 天 |

### 5.7 历史问题状态（摘要）

- **已修复**：P1-4 AI 失败缓存、P1-5 RAG 静默降级、P1-6 公开检索慢/无限流、P1-7 登录限流与令牌吊销、P1-9 活动时区、P3-1 工具状态。
- **部分仍存在**：P1-1 长任务同步（B-12）、P2-8 内部异常文本、P2-10 会话/消息分页。
- **仍存在**：P2-6 知识详情公开（B-14）、P2-7 向量化失败 2xx（B-20）、P2-20 checkpoint/uploads 未隔离（B-15）、P3-6 排序无 id（B-29）。

### 5.8 需要产品/部署确认的事项

1. **知识库详情是否对游客开放**（B-14）：若条目只用于公开引用，可保留；若含管理员上传的内部 PDF，应改为登录/管理员可见。
2. **活动目录与对话工具的权限是否一致**（B-11）：活动面向校内还是公开。
3. **在线目录限流按账号还是 IP**（B-09）：校园 NAT 场景建议按账号。
4. **`/health/ready` 的嵌入是否算核心依赖**（B-30）：离线浏览场景应降级为 degraded。
5. **1.4s CPU 重排是否可接受**（B-17）：无 GPU 部署需决定降级/减候选/关重排。

---

## 6. 前端 UI/UX 与性能审查

### 6.1 总体判断

前端基础盘扎实：12 个守卫脚本全通过，Prettier 统一，`style.css` 141 个 CSS 变量/亮暗两套，100+ 处 aria 标注，13 个组件/页面处理 `prefers-reduced-motion`，`BaseModal` 统一焦点陷阱/Esc/焦点归还，`isImeEnter()` 全站统一中文输入法回车保护。历史 3 个 P1（IME 回车、管理端弹窗错误、活动编辑器 Esc）全部修复。

本次未发现前端功能阻断；主要问题是**巨型 SFC、硬编码颜色、窄屏适配、流式 Markdown 性能**，以及构建产物体积增长（但大依赖均已懒加载）。

### 6.2 页面记分卡（摘要）

| 页面 | 亮点 | 主要问题 | 级别 |
|---|---|---|---|
| ChatView | 两栏布局、会话分组、过程时间线、SSE 状态隔离、IME 保护 | 390px 下 240px 抽屉占 62%，可见对话区窄（覆盖式抽屉，可选优化）；长回答流式 Markdown 未实测 | P3 |
| BookSearchView | URL 驱动两级检索、分页完整 | 窄屏表格可能横溢（未实测）；多关键词后端语义待修 | P2（后端 B-10） |
| BookDetailView | 深链/返回兜底完整 | 无独立问题 | — |
| BorrowingView | 到期日边界正确、aria | 窄屏表格可能横溢（未实测） | P3 |
| MemoryView | 可见性设置/重建/清空分离 | 无 | — |
| RegulationView | 分类收敛、管理员 CRUD 完整 | 历史删除错误位置未验证 | 待实测 |
| SpecialCollectionView | 四展区深链、G6/详情异步、aria 丰富 | 2936 行巨型 SFC；约 35 处硬编码色 | P2/P3 |
| ExhibitionView | standalone、章节导航完整 | 硬编码暖色 | P3 |
| ScholarProfileView | 论文+关系+同机构并排 | 硬编码暖色 | P3 |
| LibraryLayoutView | 三维轴测、分级定位 | 597KB chunk（gzip 152KB，路由懒加载）；硬编码 3D 背景/文字色 | P2/P3 |
| LatestNewsView | 状态筛选/搜索/aria | 无重大问题 | — |
| ActivityCenterView | 双视图分离、脏检查已修复 | 1585 行偏大 | P3 |
| CommunityView | ECharts 按需加载 | 图谱暗色重绘已实现（推断无问题） | — |
| SpaceView | 七请求并发 + useAsyncGuard、AI 面板隔离 | 历史“无响应式”已修复 | — |
| InsightsView | 类别元数据后端化 | 无重大问题 | — |
| KnowledgeManageView | PDF/微信导入、批量操作 | 历史批量删除进度未验证 | 待实测 |
| AdminDashboard | 弹窗内错误/保存禁用已修复 | 1856 行巨型 SFC | P2 |
| AdminSyncView | 任务筛选 + 图表 | 无重大问题 | — |
| SourceDetailView | 薄页面 | 无独立问题 | — |

### 6.3 前端问题清单（经队长重新定级）

| ID | 级别 | 问题 | 位置 | 证据 | 影响/建议 | 工作量 |
|---|---|---|---|---|---|---|
| F-01 | P2（WS4 原标 P1） | `SpecialCollectionView` 2936 行巨型 SFC | `frontend/src/views/SpecialCollectionView.vue` | 静态行数 | 可维护性/改动风险；建议按 items/graph/curation/manage 拆子视图 | L |
| F-02 | P2（WS4 原标 P1） | `AdminDashboard` 1856 行 SFC | `frontend/src/views/AdminDashboard.vue` | 静态行数 | 建议按索引/图书/用户拆子组件 | M |
| F-03 | P3 | DH/布局硬编码色值 | `SpecialCollectionView.vue:1874-2303`、`ExhibitionView.vue:422-435`、`ScholarProfileView.vue:394-432`、`LibraryLayoutView.vue:444-449`、`LayoutScene.vue:787/836` | 抽查确认至少 14 处命中 `#f7f1e5/#e8c9a0/#fbf6ea/#f0eee6/#17181a`；WS4 统计约 35+ 处 | 维护/调色一致性；不一定是暗色 bug（3D 深色背景可能是设计选择）；建议视觉走查后收敛令牌 | M |
| F-04 | P2（公网/弱网） | `/layout` chunk 596.65 KiB raw / 151.82 KiB gzip，three.js + OrbitControls | `LibraryLayoutView.vue`、`LayoutScene.vue:17-18` | 构建产物 | 路由懒加载，不影响首屏；弱网首次进入可感知；可延迟初始化/按需加载 OrbitControls | S/M |
| F-05 | P3（内网可接受） | `GraphCanvas` chunk 1,390.42 KiB raw / 399.64 KiB gzip（G6） | `GraphCanvas.vue` | 构建产物；已 `defineAsyncComponent` | 特藏图谱 tab 首次打开较慢；G6 子模块拆分可行性需验证 | M |
| F-06 | 不适用（纠正） | WS4 称“ECharts 全量包”；实际已按需注册 | `frontend/src/utils/echarts.js:7-25` | 只注册 Bar/Graph/Heatmap/Line/Pie + 必要组件 + Canvas | **不是问题**；649KB chunk 是这些模块的固有体积；进一步优化需按页拆分/减少图表类型，非快速收益 | — |
| F-07 | 正面 | MarkdownContent 181.88 KiB / 71.69 KiB gzip，highlight.js 已按需 | `MarkdownContent.vue`、`utils/markdown.js` | 构建产物 | 合理 | — |
| F-08/F-09 | P3（未实测） | BookSearch/Borrowing 窄屏表格可能横溢 | 两视图表格 CSS | WS4 静态推断 | 需 390px 浏览器确认；可加 `overflow-x:auto`/卡片变体 | S |
| F-10 | P3（可选） | ChatView 240px 抽屉在 390px 占 62% | `ChatView.vue:529-537`；`@media max-width:1023px` 抽屉 | 240/390≈61.5% | 覆盖式抽屉，选择会话时遮挡对话；可收 200px/85vw，非缺陷 | S |
| F-11 | P3（推断） | 流式 Markdown 40ms 节流，超长回答重复完整解析 | `ChatBubble.vue:50-65` | 静态阅读 | 长回答帧率风险未实测；可增量/分段解析 | M |
| F-12/F-13 | 待实测 | 批量删除进度、规章删除错误位置 | `KnowledgeManageView`、`RegulationView` | 历史问题，未验证当前状态 | 不做结论；浏览器走查后决定 | S |
| F-14..F-20 | 正面 | DataTable 合理、141 CSS 变量、aria 广泛、reduced-motion 覆盖、IME 保护、活动 Esc、管理端错误显示 | 各文件 | 静态/守卫 | 保持 | — |

### 6.4 构建与首屏

- 总构建：98 文件，4.38 MiB raw / 1.52 MiB gzip。
- 大 chunk 均已懒加载：GraphCanvas（特藏 tab）、ECharts（空间/社群/同步）、LibraryLayout（`/layout` 路由）、DataTable（管理端）。
- 首屏 `/chat` 关键路径约 237 KiB gzip（index 93 + ChatView 18 + Markdown 72 + client 19 + runtime 26 + pinia 3，WS4 估算）；未做真实 Lighthouse，不能当作 LCP 实测。
- 与 2026-10-21 历史基线（dist 约 2.1 MB）不可直接比较：历史快照自述已过期，当前新增 three.js、G6、自托管字体；Markdown chunk 反而从 1015 KB 降到 181.88 KiB，特藏首屏从 471 KB 降到 52.26 KiB（G6 拆出）。
- 结论：当前体积对内网/演示可接受；若要公网/弱网，先做真实 bundle budget 与首屏指标，再决定是否拆 G6/three/ECharts。

### 6.5 可访问性、响应式、暗色主题

- 可访问性：`role="dialog"`+`aria-modal`、焦点陷阱、Esc、焦点归还、`aria-label`/`aria-live`/`role="alert"`/`role="tablist"`、`prefers-reduced-motion`、`color-scheme`、skip-link、sr-only、表单 ≥16px、图表/3D `role="img"`+`aria-label` 均有静态证据。
- **未全面审计**：触控目标 ≥44px（按钮高度 32–40px，宽度由内容决定）；图表/G6/3D 的键盘等价操作；真实读屏顺序。
- 响应式：静态看 18/19 页有断点处理；`ChatView` 抽屉宽度、`BookSearch/Borrowing` 表格横溢是待实测点；未做真机/浏览器矩阵。
- 暗色主题：页面/卡片/导航/表单/语义色走令牌；ECharts/G6 监听 `themechange`；DH/3D 有硬编码色，需视觉走查确认是否设计选择。**未实测**。

### 6.6 前端-后端契约风险

1. SSE 帧顺序：前端依赖 `cards`/`sources`/`title` 早于 `done`；后端若乱序会导致卡片/引用丢失。
2. `process_steps`：历史回放优先读它，旧消息退回 `tool_steps`；新消息必须带 `process_steps`。
3. `attachment_name`：前端发送时带，后端必须落库才能回放。
4. 422 `detail` 数组：前端 `detailText` 拼接；后端改格式会破坏错误展示。
5. 分页 `itemCount`：管理端 Naive 表格需 `remote` + `itemCount` 同时传。
6. `GET /books` 多关键词语义（B-10）：修复前前端不应假设与对话工具一致。
7. 特藏图谱 `evidence` vs `source_span`、`focus.edge_count` vs `triple_count`、`truncated` 必须展示。
8. 展览可能因归档/删除出现空 `item_title`（B-07），前端不得伪造。

---

## 7. 横向系统风险

| ID | 风险 | 说明 | 缓解 |
|---|---|---|---|
| X-01 | 单进程假设是全局耦合点 | 内存限流、任务注册表、附件暂存、兴趣图谱快照、布局缓存、Chroma PersistentClient、SQLite 单写者均按单进程设计 | 明确部署约束；不要加 worker；若扩容先改共享存储/任务队列 |
| X-02 | SQLite + Chroma 双存储非原子 | 正文在 SQLite、向量在 Chroma；写入顺序/失败回滚/归档过滤/重建靠应用层 | 保持“先算嵌入再删旧向量”等回归绊线；增加对账/重建工具；考虑 outbox（长期） |
| X-03 | “文档即事实源”但检查面过窄 | `check_docs.py` 只覆盖 10 个计数；路由/组件/侧栏/权限页面/数据规模不在检查面 | 扩展检查项；把路由记录、组件、侧栏、权限页面纳入自动校验 |
| X-04 | 启动降级边界不完全 | DB/Chroma 初始化阻塞且未捕获；重排/嵌入/对话/同步可后台降级 | 明确 Chroma 损坏的启动策略；健康检查分层；启动失败快速退出（B-02） |
| X-05 | 模型成本/安全边界 | 游客默认可调用付费 DeepSeek；限流为内存实现；`off` 不阻止 LLM 外呼；审计仅日志 | 部署前确认预算/Key；游客配额；完全离线设 `LLM_PROVIDER=ollama`；审计/告警 |
| X-06 | 可观测性不足 | request_id 未进普通日志；无指标/追踪 | 加 request_id filter、延迟/LLM/RAG/队列/DB busy 指标 |
| X-07 | 发布卫生/无 CI | 无 CI；工作树长期大量未提交；无 LICENSE（历史审查提及） | 建立最小 CI（pytest/ruff/check_docs/verify/build）；发布前干净 clone；补 LICENSE |
| X-08 | 演示安全边界 | 默认 `admin/123456`、无 TLS、JWT 7 天、令牌存浏览器 | 仅本机/内网；公网前改密、禁演示账号、TLS、短令牌/刷新策略 |

---

## 8. 优化路线图

### 8.1 P0（发布前，立即）

| 动作 | 验收 |
|---|---|
| 把 13 个产品相关未跟踪路径纳入 Git；清理/忽略 `chroma_probe_*`、`backend/scripts/.tmp/`、`.workbuddy-ai/` 等审查产物 | `git status` 干净；干净 clone 后 `pytest`、`npm run build` 通过 |
| 加提交前检查：已跟踪代码 import/路由引用的文件必须被跟踪 | 脚本在缺文件时非零退出 |
| 在干净 clone 上跑完整门禁 | 8 项全绿；记录耗时 |

### 8.2 P1（试点/公开前）

| ID | 动作 | 为什么 | 验收 |
|---|---|---|---|
| B-02 | `run.py` 用 `asyncio.wait` 处理 serve 提前返回并退出 | 避免“进程活着但没监听” | 占用端口启动，进程非零退出；正常启动不受影响 |
| B-03 | 官网同步拆事务：先 commit，事务外嵌入，短事务回写 | 避免写锁跨网络 | mock Ollama 延迟 5s，同时写请求不 500/不长时间等锁 |
| B-04 | LLM 显式 timeout + 独立有界执行器 + 总预算 | 避免线程耗尽/无限等待 | 注入 30s 延迟，请求按预算失败；线程池不被占满 |
| B-10 | 本地多关键词拆词（复用 `keyword_conditions`） | 核心检索可用性 | `q=三体 黑暗森林` 命中；单关键词/FTS 语义不回归 |
| B-15 | 测试隔离 `CHECKPOINT_DB_PATH`/`UPLOAD_DIR` | 测试不碰生产数据 | 测试后生产 checkpoint/uploads mtime 不变 |

### 8.3 P2（下一迭代）

- **数据一致性**：B-05 事务边界（索引/策展/推广）、B-06 PDF 状态回收、B-07 归档/展览一致性、B-16 Chroma 写锁。
- **安全/权限**：B-08 健康检查脱敏、B-09 限流身份、B-11 活动权限统一、B-14 知识详情策略、B-31 社区用户名/审计。
- **API/长任务**：B-12 迁移知识/规章/公众号同步到任务注册表；B-19 PDF 页数上限；B-20 向量化失败契约。
- **性能**：B-17 重排/嵌入分池、候选数/开关；图谱统计/空间看板缓存；管理端 COUNT；2 字检索连接/排序优化；在线 OPAC 并行/缓存。
- **前端**：F-01/F-02 SFC 拆分；F-03 硬编码色视觉走查后令牌化；F-08/F-09 窄屏表格；F-11 流式 Markdown；F-04/F-05 按真实预算决定是否进一步拆 chunk。
- **文档**：D-04、D-06、D-13（P2）；D-01–D-03、D-05、D-07–D-12、D-14、D-15（P3）；扩展 `check_docs.py`。
- **可观测性**：B-18 request_id/指标。

### 8.4 P3（持续/ backlog）

- B-21–B-31 的局部修复；文档计数；触控目标 ≥44px；3 个 skipped 用例原因；`pip-audit`/`npm audit`；LICENSE；真实浏览器/真机走查；SSE 断线重连；语音输入；3D 性能；管理端批量删除/规章删除错误位置的实测与修复。

### 8.5 时间建议

- **0–2 天**：P0 发布清单 + B-10 + B-02 + B-15（低风险、高收益）。
- **3–5 天**：B-03 + B-04 + B-08 + B-09 + B-19 + B-20（事务/超时/契约）。
- **1–2 周**：B-05/B-06/B-07/B-16 + 前端窄屏/SFC 拆分 + 文档 P2/P3。
- **2–4 周**：性能专项（重排/缓存/OPAC/2 字检索）、可观测性、CI、浏览器 E2E。

---

## 9. 验证、发布与回滚建议

### 9.1 合并前

1. 干净 clone（仅 tracked 文件）跑：`pytest -q`、`ruff check app tests`、`ruff format --check app tests`、`check_docs.py`、`npm run verify`、`npm run build`、`npm run format:check`。
2. 检查 `git ls-files` 与 `main.py`/`router/index.js` 的 import 图，确保无“已跟踪代码引用未跟踪文件”。
3. 前端在 1440/1024/768/390 四断点做一次真实浏览器走查；暗色主题至少覆盖 Chat/Books/Special/Layout/Admin。
4. 后端在隔离库上做 SSE/登录/上传/断连冒烟；不要连生产 DB/Chroma。

### 9.2 需要补的测试

- 多关键词检索（`三体 黑暗森林`）、FTS/扫描两条路径排序稳定性（B-10/B-29）。
- 官网同步写锁并发（B-03）、LLM timeout/线程池（B-04）。
- `SQLITE_BUSY_SNAPSHOT` 复现（B-05）、Chroma 并发写（B-16）。
- PDF 重启后状态回收（B-06）、归档/删除展览一致性（B-07）。
- 端点认证矩阵/限流身份（B-09/B-11/B-14）、`/health/ready` 脱敏（B-08）。
- 测试 checkpoint/uploads 隔离（B-15）。
- 前端 390px 表格/抽屉、SSE 断线、附件回放、暗色图表。

### 9.3 灰度/开关

- 本项目单机部署，无服务网格；用 **功能开关 + 数据库备份** 代替灰度：
  - 在线同步/OPAC/联网搜索继续由 `ONLINE_DATA_MODE` + 细粒度开关控制；修复先用 `off` 验证本地路径。
  - 重排可用 `RAG_RERANK_ENABLED=0`/候选数降级；模型 Provider 可切 Ollama。
  - 索引重建/策展等长任务先在测试库跑，再在生产低峰执行。
- 任何数据库迁移前备份 `library.db`/`chroma_db`；记录 `PRAGMA user_version`。

### 9.4 监控指标

- 请求：P50/P95/P99、5xx、429、SSE 首帧/断连率。
- 模型/RAG：LLM 延迟/失败/重试、RAG 嵌入/Chroma/重排耗时、队列深度、降级次数。
- DB：`database is locked`/`SQLITE_BUSY` 计数、慢查询、WAL 大小。
- 任务：running/interrupted/failed、单飞 409。
- 前端：首屏 LCP/CLS（真实用户）、chunk 下载失败、路由错误。
- 成本：DeepSeek/搜索调用次数与 token。

### 9.5 回滚

- 代码回滚：按小 commit 回退；本次路线图不涉及不可逆 schema 变更（若后续新增列，必须 `_run_migrations` + 备份）。
- 数据回滚：迁移前备份 `library.db`、`chroma_db`；索引重建前的集合清空需保留旧集合/快照；特藏归档保留向量。
- 开关回滚：关闭在线同步/重排/联网搜索；切回本地模型。
- 回滚条件：5xx/429 明显上升、SSE 断连率上升、DB busy 增多、索引任务失败率上升、首屏指标退化。

---

## 10. 未验证项与待确认

### 10.1 未验证项

| 项 | 原因 | 建议 |
|---|---|---|
| 浏览器渲染/SSE/移动端/暗色主题 | 未启动 8000/5173 | 隔离环境启动前后端，三身份走查 + 截图 |
| 真实 DeepSeek/Ollama/OPAC/微信/搜索 | 未联网/无凭据 | 测试 Key + mock/隔离环境；先只读检索与 `/health/ready` |
| 并发/压测/`SQLITE_BUSY_SNAPSHOT` | 未复现 | 测试库开长读事务 + 并发写；同步 mock 慢 Ollama |
| Chroma 运行层条数/健康/归档向量 | 未打开生产 Chroma | 通过 `/admin/indexes/status` 或只读脚本；勿另起 PersistentClient |
| 3 个 skipped 用例 | 未带 `-rs` | 重跑 `pytest -q -rs` |
| 管理端登录/越权/限流分桶 | 仅验证 student1 读接口 | 管理员三身份矩阵测试 |
| 干净 clone/HEAD 对比 | 禁止切分支 | 独立 worktree 重建 HEAD；对比当前工作树 |
| 安全扫描/依赖漏洞 | 未跑 `pip-audit`/`npm audit` | 可联网环境执行；Chroma advisory 无修复版本，保持嵌入式 |
| 前端 F-12/F-13 | 未浏览器实测 | 走查 `KnowledgeManageView`/`RegulationView` |
| `/docs` 404 | 未发 HTTP | 启动后 `curl` 验证，或按配置推断 |

### 10.2 待确认（产品/部署）

1. 知识库详情是否允许游客读取（B-14）。
2. 活动目录是否对游客开放（B-11）。
3. 在线目录限流按账号还是 IP（B-09）。
4. `/health/ready` 的嵌入是否算核心依赖（B-30）。
5. CPU 重排 1.4s 是否可接受，是否需要默认关重排/减候选（B-17）。
6. 前端是否要求公网/弱网体验；若是，需要真实 bundle budget 与首屏指标（F-04/F-05/F-06）。

---

## 附录 A：文档偏差清单（D-01–D-15）

| ID | 级别 | 位置 | 问题 | 建议 |
|---|---|---|---|---|
| D-01 | P3 | `README.md:322-345` | 端点表 health 两行、缺 layout 3 个；行合计 138、表尾 137、正文 140 | 合并 health 为 3，新增 layout 3，合计 140；纳入脚本检查 |
| D-02 | P3 | `backend/README.md:78-99` | 写“20 个模块，140 个端点”；分模块计数和 132；与同文件 238 行“21/140”矛盾 | 改 21；按实测更新分模块计数或删逐模块表 |
| D-03 | P3 | `backend/README.md:421-435` | 标题“Space（8）”表内 11 行，混入 layout 3 个 | 移出 layout 小节 |
| D-04 | P2 | `README.md:77`、`backend/README.md:41/968`、`DEPLOY.md:305`、`start.py:468` | `ENABLE_API_DOCS` 默认 false，但仍直接给 `/docs` 链接并打印 | 注明需设 `ENABLE_API_DOCS=true`；`start.py` 按配置打印 |
| D-05 | P3 | `README.md:105` | `student2` 写“李四，大一”，种子为“小孙，研一” | 以 `seed_data.py` 为准更新 |
| D-06 | P2 | `README.md:439`、`backend/README.md:833`、`DEPLOY.md:266/270/541` | 453,233 册/395 MB/6 条洞察；实测 453,255/612.8 MiB/18 条 | 更新并注明数字随导入/刷新变化 |
| D-07 | P3 | `frontend/README.md:62/126` | “22 条路由记录（19+4）”自相矛盾；实际 23；缺 `/layout` | 改 23，补 layout |
| D-08 | P3 | `frontend/README.md:29/107`、`README.md:520` | 组件 27→29；verify 11→12；composables 缺 `useThemeMode` | 更新清单 |
| D-09 | P3 | `frontend/README.md:167/193/204-206` | 菜单 14/6/10/14；实际 15/7/11/15 | 全部 +1，补“馆藏布局” |
| D-10 | P3 | `AGENTS.md:311` | “14 个图标”实际 15 | 改 15 或改“每个菜单项图标两两不同” |
| D-11 | P3 | `README.md:357-358` | 游客 7/学生 12；实际 11/15/19 | 改为 11/15/19 或差集写法 |
| D-12 | P3 | `OPAC_API.md:38` | 摘要仍称硬编码年份/索书号未大写等历史问题；当前已修复 | 删句或标注“历史问题已修复” |
| D-13 | P2 | `README.md:84`、`frontend/README.md:24-25`、`DEPLOY.md:317` | `npm ci` 未带 `--allow-remote=all`；`start.py:210` 已带 | 三条命令统一加参数 |
| D-14 | P3 | `README.md:36-42` | 写“拉取 Ollama 模型”；`start.py` 只检查/告警 | 改为“检查模型，缺失提示 `pull_models.py`” |
| D-15 | P3 | `README.md:383` vs `config.py:293` | 关闭重排“0.3s” vs “0.1s”，口径未说明 | 统一口径并实测 |

**汇总**：P0 0、P1 0、P2 3（D-04/D-06/D-13）、P3 12；均为 S 工作量。

## 附录 B：历史问题状态

| 历史项 | 状态 | 当前证据 |
|---|---|---|
| P1-1 长任务同步 | 部分仍存在 | B-12；知识/规章 reindex-all、latest-news/sync、公众号同步、单条 refine 仍同步 |
| P1-4 AI 失败缓存 | 已修复 | `analysis_service.py:271-273` 失败不写库 |
| P1-5 RAG 静默降级 | 已修复 | `rag_service.py:154-157` 返回 error；工具转可读提示 |
| P1-6 公开检索慢/无限流 | 已修复 | FTS + 2 字扫描 + READ_LIMIT |
| P1-7 登录限流/令牌吊销 | 已修复 | 双桶 + dummy bcrypt + `token_version` |
| P1-9 活动时区 | 已修复 | `now_local_naive()` + schema 归一化 |
| P2-6 知识详情公开 | 仍存在 | B-14 |
| P2-7 向量化失败 2xx | 仍存在 | B-20 |
| P2-20 checkpoint/uploads 未隔离 | 仍存在 | B-15 |
| P3-6 排序无 id | 仍存在 | B-29 |
| P3-1 工具状态恒 done | 已修复 | `chat.py:147-151` 从摘要推导 failed |

## 附录 C：证据与命令

- 门禁日志：`.workbuddy-ai/review/artifacts/backend-pytest.log`、`ruff-check.log`、`ruff-format-check.log`、`check-docs.log`、`frontend-verify.log`、`frontend-build.log`、`frontend-format-check.log`、`import-baseline.log`、`importtime.log`。
- 性能/SQL：`.workbuddy-ai/review/artifacts/api-latency.*`、`service-latency.*`、`combined-latency.*`、`sql-baseline.*`。
- 四份详细报告：`.workbuddy-ai/review/01-implementation-path.md`、`02-backend-ai-audit.md`、`03-verification-baseline.md`、`04-frontend-ux-audit.md`。
- 关键命令：
  - `cd backend && .venv/Scripts/python.exe -m pytest -q --durations=20`
  - `.venv/Scripts/python.exe -m ruff check app tests`
  - `.venv/Scripts/python.exe -m ruff format --check app tests`
  - `.venv/Scripts/python.exe scripts/check_docs.py`
  - `cd frontend && npm run verify && npm run build && npm run format:check`
  - 只读 SQL：`sqlite3.connect('file:data/library.db?mode=ro', uri=True)`
  - 只读 API：`httpx.ASGITransport(app=app)` + 生产库只读副本，不启动 uvicorn。

## 附录 D：审查产物说明

本次审查新增：

- `docs/review/2026-11-06-full-review.md`（本报告）。
- `.workbuddy-ai/review/00-plan.md`、`00-common-rules.md`、`01-...`、`02-...`、`03-...`、`04-...` 与 `artifacts/`。

未修改任何源码、配置、依赖、数据库、向量库或上传目录；`frontend/dist` 由门禁构建重建（gitignore），测试使用隔离临时库。工作树中的 `.workbuddy-ai/`、`chroma_probe_*`、`backend/scripts/.tmp/` 属于审查/探针产物，不是产品文件，发布前应清理或加入忽略规则。

---

**最终结论**：当前工作树**可演示、可回归**，但需先完成 P0 发布清单与 P1 四项修复，才适合对外试点；公开生产前还需处理 P2 的并发/数据一致性/权限与性能项，并完成未验证的浏览器、真实模型、并发与安全扫描。按本报告路线图分阶段修复，可将风险控制在可回滚的小步内。

# AI 图书馆项目深度审查报告（只读，历史快照）

> **历史快照**：本文件记录的是 2026-10-21 的审查结论与本文件写作时的代码状态，**已不代表当前实现**。其中工具名、端点数、测试数、权限口径与密钥轮换状态均为当时结论；当前事实以 `AGENTS.md`、`README.md`、`backend/README.md` 与代码为准。
> 本文件包含历史凭据指纹，仅用于追溯，不构成当前凭据是否有效的判断。

- 审查日期：2026-10-21
- 审查对象：`main` 分支，HEAD `b0a5f78`，工作区含未提交改动
- 审查方式：源码/文档静态审查 + 只读 SQLite/Chroma 查询 + 本地隔离测试 + 前端构建
- 声明：本次审查未修改任何源代码、配置或业务数据；测试与构建仅写入已忽略目录，但发现测试会写共享 `checkpoints.db`（见 P2-20）

---

## 0. 复审记录与修订

本文件是聊天中首轮报告、后台测试/部署补充与复审结论的合并版本，已修正以下偏差：

1. **新增 P1-9：活动时间 8 小时偏移。** 首轮遗漏；已用前端 `datetime-local`、模型字段、UTC 比较和 SQLAlchemy 绑定值复现。
2. **测试隔离从“优点”修正为“部分隔离”。** `DATABASE_URL` 与 `CHROMA_PERSIST_DIR` 已隔离，`CHECKPOINT_DB_PATH` 与 `UPLOAD_DIR` 未隔离（降级为 P2-20，而不是 P1）。
3. **“TOOL_META 三处同步有测试守卫”修正为不成立。** 测试只断言后端工具集合与数量，没有任何测试读取 `frontend/src/utils/toolMeta.js`（P2-21）。
4. **社区 PII、上传 body 限制、`/knowledge/stats` 422 的定性收紧。** 前者属于产品隐私政策问题（P3/待确认），上传受 Nginx 60 MB 限制（P3/条件性），422 更像旧进程未重载（移入待确认）。
5. **公开检索性能拆成两层。** 单次 1.5 秒属于体验问题（P2），公开端点无速率限制属于可用性风险（P1 条件性）。
6. **活动时区、检查点污染、TOOL_META 守卫、测试跳过原因、文档 38/40 等增量已并入。**

P0/P1 主干结论未变：项目可演示、可回归，但不应按当前文档直接公开生产上线。

---

## 1. 已读材料与审查范围

### 1.1 仓库与规模

| 项目 | 实测 |
|---|---|
| 分支 | `main`，相对 `origin/main` ahead 2 |
| 工作区 | 7 个新增、73 个修改、19 个同时暂存/修改、2 个未跟踪，合计 106 个变更文件 |
| 后端 | `backend/app` 约 20,414 行；17 个路由模块、24 个服务模块、16 个工具、14 个 schema |
| 前端 | `frontend/src` 约 19,952 行；15 个页面、16 个 API 模块 |
| 数据库 | 29 张表；馆藏 453,255 册；知识图谱三元组 403,210；特藏 10,497；门禁 165,656 行；座位预约 49,466；备考登记 17,670；用户 63 |
| 测试 | 40 个测试模块，收集 823 个用例 |
| 构建产物 | `dist` 约 2.1 MB；Markdown chunk 1,015.47 KB（gzip 350.81 KB），特藏 chunk 471.62 KB（gzip 150.22 KB） |

### 1.2 主要材料

- 总纲：`AGENTS.md`、`README.md`、`DEPLOY.md`、`DESIGN.md`、`backend/README.md`、`frontend/README.md`
- 配置：`backend/.env.example`、`backend/requirements.txt`、`backend/requirements-dev.txt`、`backend/pyproject.toml`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/nginx.example.conf`、`frontend/vite.config.js`
- 启动与部署：`start.py`、`backend/run.py`
- 后端核心：`app/main.py`、`app/config.py`、`app/database/session.py`、`app/database/models.py`、`app/utils/auth.py`、`app/utils/rate_limit.py`
- 后端路由：`routers/chat.py`、`knowledge.py`、`special_collection.py`、`activities.py`、`latest_news.py`、`admin.py`、`books.py`、`insights.py`、`space.py`、`community.py`、`analysis.py`、`auth.py`、`health.py`、`regulations.py`
- 后端服务：`analysis_service.py`、`rag_service.py`、`special_collection_service.py`、`activity_service.py`、`latest_news_service.py`、`interest_graph_service.py`、`document_service.py`、`agent_service.py`、`attachment_service.py`、`space_service.py`、`catalog_service.py`、`book_recommend.py`
- 前端：`style.css`、`router/index.js`、`ChatView.vue`、`ChatBubble.vue`、`MessageList.vue`、`AdminDashboard.vue`、`KnowledgeManageView.vue`、`SpecialCollectionView.vue`、`ActivityCenterView.vue`、`SpaceView.vue`、`RegulationView.vue`、`BookSearchView.vue`、`SideBar.vue`、`markdown.js`、`session.js`、`specialCollection.js`、`verify_*.mjs`
- 数据/脚本：`seed_data.py`、`scripts/check_docs.py`、`tests/conftest.py`、`tests/test_exam_prep.py`、`tests/test_feedback_and_registry.py`、`tests/test_prompts.py`
- 数据库与向量库：只读 SQLite 查询、`PRAGMA index_list`、`EXPLAIN QUERY PLAN`、Chroma metadata 抽查
- git：`git status`、`git log --all -p` 的历史密钥掩码检查、`git ls-files`

### 1.3 实测与守卫

| 检查 | 结果 |
|---|---|
| `ruff check` | 通过 |
| `ruff format --check` | 166 个文件已格式化 |
| `pytest -q`（隔离库） | 820 passed，3 skipped，0 failed，141.97 秒 |
| 3 个 skip | `test_exam_prep.py` 中依赖备考数据导入的用例 |
| `check_docs.py` / `--selftest` | 10 项计数全部匹配，退出码 0 |
| 前端 `format:check` | 通过 |
| 前端 `verify` | 通过（模板绑定、图模型、图谱状态与布局、组件渲染等） |
| 前端 `build` | 通过，但 Markdown 与特藏 chunk 超过 500 KB 警告 |
| 图书检索 | `q=三体` 首页 1.52 秒 + COUNT 0.163 秒；深分页 offset 10000 约 1.4 秒；分类计数 2.4 毫秒；分类首页 55 毫秒 |
| 图谱统计 | `top_subjects` 501 毫秒；`by_predicate` 16 毫秒 |
| 向量库 | knowledge 19 向量/11 行（全 v0 分块）；regulations 10/8；特藏 10,616/10,497，115 个 entry_id 已不在 SQLite |
| 密码/令牌 | 历史提交含两组 `sk-…` API Key；Bocha 历史值与当前 `.env` 指纹一致（SHA-256 前 8 位 `d7694e1f`） |
| 依赖 CVE | `npm audit` 因 `ECONNRESET` 失败；`pip-audit` 未安装，CVE 状态待确认 |

### 1.4 审查边界

未启动浏览器做视觉/真机验收；未调用真实 LLM、Ollama、微信、搜索供应商；未做渗透测试、并发压测、备份恢复演练、第三方依赖 CVE 全量扫描。页面“美观”结论来自静态代码与构建产物，不是视觉验收。

---

## 2. 总体结论

### 2.1 主要优点

- `AGENTS.md` 对不变量、踩坑与验证方式的记录非常完整，属于同类项目中少见的工程资产。
- 对话流式收口、客户端断开处理、游客命名空间、坏 token 不降级、SSE 分帧、引用编号等关键路径实现扎实。
- SSRF 三层防护、HTML 清洗、CORS 通配与凭据处理、会话/记忆/推荐的所有者校验做得较好。
- RAG 先嵌入后删旧向量、Chroma 同步 API 下放线程、重排降级、HF_HOME/HF_ENDPOINT 的导入时序等关键细节有意识、有注释。
- 测试基线可用：820 通过、3 跳过；ruff、格式、文档计数、前端守卫与构建全部通过。

### 2.2 主要风险

1. **P0 凭据泄露**：历史提交含未轮换的 Bocha Key，当前 `.env` 仍使用同一值。
2. **P0 默认管理员口令**：按部署文档会得到 `admin/123456`，无强制改密，登录无限流。
3. **P1 长任务在 HTTP 请求内同步执行**：特藏全量重建、25 分钟向量索引、200 条活动整理等，网关超时后服务端可能仍在跑。
4. **P1 备份不可靠**：运行中的 WAL SQLite 与 Chroma 目录直接 `tar`。
5. **P1 真实规模下管理端与检索退化**：45 万册管理端只能看最新 50 本、无搜索；公开检索最坏约 1.7 秒/次且无限流。
6. **P1 失败被当成成功**：AI 解读失败文本入库并缓存；向量库故障被 RAG 静默变成“未找到”。
7. **P1 活动时间 8 小时偏移**：前端本地时间与后端 UTC 比较混用。
8. **P2 测试隔离不完整**：checkpoint 与 uploads 未隔离。

### 2.3 适用性判断

- **演示、竞赛、校内小规模**：可用，功能完整，守卫脚本有价值。
- **公开生产、真实多用户、45 万册/410 万行**：不具备直接上线条件，需先完成 P0/P1 整改。

---

## 3. 文档与实现交叉验证

| 文档声明 | 实现/实测 | 结论 |
|---|---|---|
| 105 个端点、17 个路由、16 个工具、29 张表、24 服务、15 页面、823 测试 | `check_docs.py` 与 `pytest --collect-only` 匹配 | 总量一致 |
| README 端点表 knowledge 10、insights 4，合计 103 | 实际 knowledge 11、insights 5，路由装饰器合计 105 | 不一致；`README.md:267` 与 `README.md:269` 表内矛盾 |
| 知识库分类/来源固定中文，PDF 上传会归一化 | 分类在 `routers/knowledge.py:266` 归一化；精炼 PDF 首条写入 `source="pdf"`（`routers/knowledge.py:482`） | 不一致；与 `backend/README.md:295`、`AGENTS.md` §5 冲突 |
| `npm ci` 必须带 `--allow-remote=all` | `AGENTS.md:747`、`frontend/README.md:25` 有说明；`DEPLOY.md:210`、`README.md:82` 写裸 `npm ci` | 不一致 |
| `ADMIN_AI_LIMIT` 覆盖批量整理、AI 策展、PDF 整理、官网同步 | 批量整理、PDF、官网同步有；单条活动 refine、特藏 extract、graph rebuild 没有 | 部分不一致 |
| 活动无结束时间按“当天结束”兜底 | 代码用 `start_at + 1 day`；09:00 活动次日 09:00 仍算进行中 | 不一致；`services/activity_service.py:208/211` |
| 演示账号 `student2` 为“李四，大一，中国古代文学” | 种子数据为“小孙，研一” | 不一致；`README.md:103`、`seed_data.py:114` |
| 测试用 `setdefault` 重定向 CHROMA | conftest 强制覆盖，不是 setdefault | 不一致；`backend/.env.example:175` |
| backend README 称 38 个测试模块 | 实际 40 个 | 不一致；`backend/README.md:69` |
| 游客按 IP 限流、坏 token 不降级、草稿不泄露、RAG 先嵌入后删 | 代码逐项成立 | 一致 |
| 测试隔离良好 | 业务库/向量库隔离；checkpoint/uploads 未隔离 | 部分一致 |
| 单进程运行 | 文档与实现一致；SQLite + 嵌入式 Chroma | 一致 |
| 105 端点 | 路由装饰器 105；根 `/` 另计 | 一致（口径需说明） |

---

## 4. 分维度评估

| 维度 | 结论 | 关联问题 |
|---|---|---|
| 架构 | 分层清楚，单一事实源意识强；缺少后台任务层，SQLite/Chroma 双写无对账，路由内嵌长流水线 | P1-1、P2-16、P2-17 |
| 代码质量 | lint/格式全绿，注释质量高；存在 500–1300 行模块、重复检索实现、宽泛异常与内部异常外泄 | P2-7、P2-8、P3-7 |
| 页面美观/UX | 设计 token 完整、亮暗主题齐全、对话两栏与共享组件统一；暗色局部不可读、对比度不足、分页与键盘可达性缺口明显 | P2-11、P2-12、P2-13 |
| 依赖安全 | SECRET_KEY 黑名单、SSRF、HTML 清洗、CORS、IDOR 较好；存在 P0 历史密钥、Python 依赖未锁、无 SCA、无 TLS | P0-1、P1-8、P2-15 |
| 性能 | 演示规模无感；真实馆藏下公开检索最坏 1.5 秒、图谱统计 0.5 秒；长任务与全量嵌入缺少并发/缓存上界 | P1-6、P2-9、P2-10、P2-13 |
| 测试 | 820 通过、3 跳过；无覆盖率门槛、无浏览器 E2E、无压测/安全测试、无 CI；checkpoint 隔离缺失 | P2-20、P2-21、P3-10 |
| 部署配置 | DEPLOY 完整，Nginx SSE/代理头/上传大小说明到位；TLS、备份、默认口令、npm ci、健康检查是缺口 | P1-2、P1-8、P2-15 |
| 数据权限 | 会话、记忆、推荐、借阅、画像的所有者校验扎实；知识详情公开面、工具权限口径、社区 PII 需复核 | P0-2、P1-7、P2-4、P2-6、P3-11 |
| 可观测性 | 日志轮转和聊天错误编号可用；健康检查静态，无指标、审计、成本追踪，AI 失败还会被缓存 | P1-4、P1-5、P2-14 |
| 文档一致性 | 计数和多数约定一致，AGENTS 质量高；端点分项表、PDF 来源、npm ci、默认口令、活动时间、student2 存在漂移 | P2-19、P3-10 |

---

## 5. 问题清单（P0–P3）

标记说明：**【事实】** 有代码/数据/命令证据；**【推断】** 由代码路径或规模推导，未做运行时验证；**【建议】** 处置方向。

### P0

#### P0-1 历史提交包含未轮换的 API Key

- **【事实】** `git show 879ee09:backend/.env.example` 中出现两组 `sk-…` 密钥；当前 `backend/.env` 的 Bocha 值与历史值的 SHA-256 指纹一致（前 8 位 `d7694e1f`），说明该 Key 未轮换。历史中的 DeepSeek Key 与当前 `.env` 不同，疑似已轮换，但旧值仍在历史中。
- **【事实】** 提交 `879ee09` 在 `origin/main` 可达，远程为 `gitee.com/isiou/smart-library-agent`；`SECRET_KEY` 有历史值黑名单（`backend/app/config.py:353`），但不覆盖 API Key。
- **【推断】** 任何能读取仓库历史的人都能盗刷搜索/LLM 配额；若仓库公开或曾被克隆，应视为已泄露。
- **【建议】** 先轮换/吊销 Bocha（必须）与旧 DeepSeek Key，再评估用 `git filter-repo`/BFG 清理历史并设为私有。轮换优先于改写历史。
- **【待确认】** Gitee 仓库可见性、历史克隆数量、旧 DeepSeek Key 是否仍有效。

#### P0-2 默认管理员口令随部署流程落地

- **【事实】** `backend/seed_data.py:89` 无条件创建 `admin/123456`；`DEPLOY.md:139` 要求运行该脚本，`DEPLOY.md:223/226` 直接用该口令登录验证；`README.md:101` 公开列出账号密码。
- **【事实】** `User` 模型没有强制改密或首次登录标记（`backend/app/database/models.py:33` 起）；登录端点没有限流或锁定（`backend/app/routers/auth.py:18`）；DEPLOY 全文没有“部署后修改管理员密码”的步骤。
- **【影响】** 按文档部署并暴露到校园网/公网，管理员账号可被直接接管。
- **【建议】** 生产禁止播种演示账号；首次登录强制改密；登录失败限流/锁定；删除文档中的默认口令；提供自助改密。若保留演示模式，用独立 `DEMO_MODE` 隔离。

### P1

#### P1-1 长耗时 AI 任务在 HTTP 请求内同步执行

- **【事实】** 特藏 `POST /graph/rebuild` 一次载入全部 10,497 条并逐条调用 LLM（`backend/app/routers/special_collection.py:557`）；特藏 `reindex` 文档自述 10,417 条约 25 分钟（同文件 `:595`）；活动 `refine-batch` 上限 200 条、每条 8–20 秒（`backend/app/schemas/activity.py:173`、`routers/activities.py:220`）；官网同步也在请求内抓取并审核（`routers/latest_news.py:89`）。
- **【事实】** 前端对这些请求设置 `timeout: 0`（`frontend/src/api/specialCollection.js:11`），页面会无进度地挂住。
- **【影响（推断）】** 反向代理/浏览器超时后客户端显示失败，服务端可能仍在跑并继续计费；重复点击会叠加任务；进程重启会留下半成品。
- **【建议】** 统一后台任务模型：任务表 + 单进程 worker + `202 + job_id` + 状态/进度查询；前端轮询；支持取消与幂等。不要简单加多 worker，除非先把 SQLite/Chroma 换成共享存储。

#### P1-2 运行中数据库/向量库的备份方式不可靠

- **【事实】** 备份命令直接 `tar` `backend/data/library.db` 与 `backend/data/chroma_db`（`DEPLOY.md:373`），而 SQLite 使用 WAL（`backend/app/database/session.py:70`）。
- **【推断】** 只打包主库可能漏掉 `-wal` 中已提交但未 checkpoint 的事务；运行中复制 Chroma 目录可能得到向量段/metadata 段不一致的快照。没有恢复演练记录。
- **【建议】** 使用 `sqlite3 library.db ".backup 'backup.db'"` 或停服务后打包；Chroma 目录在写入静止时快照；备份 `.env`；把恢复演练纳入验收。

#### P1-3 45 万册馆藏的管理端实际不可管理

- **【事实】** 管理端图书列表固定请求 `/admin/books`，不带 `page/size`（`frontend/src/views/AdminDashboard.vue:65`）；后端默认 `size=50`、最大 200，且没有 `q` 搜索参数（`backend/app/routers/admin.py:71`）。请求失败被吞成空列表（`AdminDashboard.vue:67`），页面显示“暂无图书”。
- **【影响】** 45.3 万册里只能看到/编辑最新 50 本；按书名、作者、MARC、索书号都找不到目标书；错误状态与空数据无法区分。
- **【建议】** 增加 `q/category/page/size` 与 `total`；管理端做分页、搜索和错误横幅。验收标准：任意已知书名或记录号能在 2 次交互内定位。

#### P1-4 AI 解读失败被当作成功结果缓存

- **【事实】** `build_analysis()` 捕获 LLM 异常后把 `"AI 解读生成失败：{exc}"` 写入 `summary` 并正常返回（`backend/app/services/analysis_service.py:172`）；`analyze()` 随后照常 `commit`（同文件 `:282`）。
- **【影响】** 同一份事实的后续 GET 会命中这条错误摘要，面板长期显示错误文本；异常原文还可能包含上游/路径信息。
- **【建议】** 失败不要写缓存；返回 5xx/`status=failed`；错误只进日志；给缓存加 TTL 与“失败不缓存”语义。

#### P1-5 RAG 后端故障被静默变成“没有相关规定”

- **【事实】** `retrieve_multi()` 对每个 collection 的查询异常只 `warning` 后 `continue`；所有集合都失败时返回空 `context`（`backend/app/services/rag_service.py:121`）；工具端把空上下文转成“未找到相关信息”（`backend/app/tools/knowledge_search.py:66`）。
- **【影响（推断）】** Chroma 目录损坏、collection 不可读时，模型会得到“没有检索到”的信号，进而给出确定性的“知识库没有规定”回答；用户无法区分“确实没有”与“检索坏了”。
- **【建议】** 区分“无结果”和“检索不可用”：工具返回明确错误并提示重试；健康检查暴露 Chroma/嵌入状态；对全集合失败做告警。注意嵌入失败本身会抛错，这条主要针对 Chroma 查询失败。

#### P1-6 公开检索在真实馆藏上过慢且无限流

- **【事实】** 图书检索对 453,255 行做 5 列 `LIKE '%q%'`，且每次先执行无条件 `COUNT`，再做 `ORDER BY title OFFSET`（`backend/app/routers/books.py:70`）。实测 `q=三体` 首页 1.52 秒 + COUNT 0.163 秒；深分页 offset 10000 约 1.4 秒。
- **【事实】** 该端点对游客开放且没有 `rate_limit.check`；管理端图书列表同样没有搜索条件。
- **【影响（推断）】** 单次体验明显卡顿；匿名调用方可用并发请求持续消耗 SQLite CPU，形成低成本 DoS。
- **【建议】** 引入 FTS5/trigram 索引；关键词拆词复用 `backend/app/tools/common.py:70` 的 `keyword_conditions()`；COUNT 改为可选/缓存；分页改游标；公开端点加限流。**分级：单次延迟 P2，公开端点无限制 P1（可用性）。**

#### P1-7 认证链路缺少暴力破解防护与令牌吊销

- **【事实】** 登录端点没有限流、锁定或验证码（`backend/app/routers/auth.py:18`）；`user is not None` 才调用 bcrypt，用户名不存在时响应明显更快，可用于时序枚举；改密只覆盖 hash（`routers/admin.py:229`），已签发 JWT 仍有效直到 7 天过期（`config.py:347`）；没有自助改密入口。
- **【影响】** 默认弱口令 + 无限流 = 可直接爆破；密码重置后被盗令牌仍可用；用户无法自行更换 `123456`。
- **【建议】** 登录限流/锁定 + 虚拟 bcrypt 校验抹平时序；给 JWT 加 `token_version` 或 `jti`，改密/重置时递增；提供自助改密；提高最小密码长度并禁止常见弱口令。

#### P1-8 示例部署没有 TLS，前端令牌长期落在 localStorage

- **【事实】** `frontend/nginx.example.conf:6` 只监听 80，没有证书/HSTS/CSP 等安全头；DEPLOY 没有 TLS 章节。JWT 存在 localStorage（`frontend/src/utils/session.js:31`），有效期 7 天。
- **【影响（推断）】** 明文 HTTP 下 Bearer Token 可被同链路截获；一旦前端出现 XSS，长期令牌可直接被读走；没有 CSP 会放大 XSS 影响。
- **【建议】** 生产强制 443 + HSTS；补 CSP、`X-Content-Type-Options`、`Referrer-Policy`；缩短令牌有效期或引入刷新/吊销；Nginx 示例给出 TLS 版本。**条件：若 TLS 在外层代理终止，则风险下降，但示例仍不应只给 80。**

#### P1-9 活动时间存在 8 小时偏移

- **【事实】** 前端活动编辑器使用 `<input type="datetime-local">`，直接把本地时间字符串提交（`frontend/src/views/ActivityCenterView.vue:641`），没有转 UTC。
- **【事实】** `Activity.start_at` 是 naive `DateTime`（`backend/app/database/models.py:666`）；筛选时却用 `datetime.now(UTC)`（`backend/app/services/activity_service.py:240`）。SQLAlchemy 的 SQLite 绑定保留 UTC 墙上时间、丢掉 tzinfo：实测 aware UTC 绑定为 `2026-10-21 12:21:00`，本地 naive 绑定为 `2026-10-21 20:21:00`。
- **【事实】** 因此一个本地 15:00 的活动，在本地 20:21 仍会满足 `start_at <= now` 为假，被误判为“即将开始”；实际应在 5 小时前进入“进行中”。`routers/admin.py:313` 又按 `+8` 计算“今天”，口径不一致。
- **【影响】** “即将开始/进行中/往期”整体滞后约 8 小时；“最近活动”排序与筛选在边界附近不可信；现有测试没有覆盖时区边界。
- **【建议】** 统一存 UTC：前端提交前转 UTC，或在服务端按 Asia/Shanghai 解释 `datetime-local` 后入库；筛选统一用 UTC now。若保留 naive 本地时间，则 `now` 也必须用本地时间，并统一 admin 的 `+8` 逻辑。补“本地 09:00/15:00/23:30 跨日”的边界测试。

### P2

| 编号 | 问题与证据 | 性质 | 影响 | 建议 |
|---|---|---|---|---|
| P2-1 | PDF 精炼路径首条写入 `source="pdf"`（`backend/app/routers/knowledge.py:482`），同批其余写中文；前端直接显示 `entry.source`（`frontend/src/views/KnowledgeManageView.vue:488`）。PDF 弹窗默认分类 `general`（`frontend/src/components/knowledge/PdfUploadDialog.vue:13`），选项全是中文 | 事实 | 界面出现英文 `pdf` 标签，违反“库里存中文”的不变量；弹窗初始下拉显示为空 | 写入前统一 `normalize_knowledge_source()`；弹窗默认值改为“通用资料”；补 PDF 流水线回归测试 |
| P2-2 | 活动 `end_at` 为空时用 `start_at + 1 day`（`backend/app/services/activity_service.py:211`），注释却写“当天末尾”；更新接口 `exclude_none=True`（`backend/app/routers/activities.py:137`） | 事实 | 09:00 的活动次日 09:00 仍被算作进行中；`end_at`/地点等字段无法清空 | 改为当天 23:59:59 或 `date(start_at,'+1 day')`；更新接口区分“未提交”和“显式 null”；补测试 |
| P2-3 | 管理端 AI 限流覆盖不全：单条活动 refine（`backend/app/routers/activities.py:228`）、特藏 extract（`routers/special_collection.py:527`）、graph rebuild（同文件 `:550`）未调用 `rate_limit.check` | 事实 | 管理员可循环触发高额 LLM 调用；与 AGENTS 的 ADMIN_AI_LIMIT 声明不符 | 所有付费 AI 端点统一接入 `ADMIN_AI_LIMIT` 或独立桶；补端点清单测试 |
| P2-4 | 工具权限与 HTTP 权限不一致：`collection_insights` 只校验 `uid`（`backend/app/tools/collection_management.py:36`），`space_utilization` 同理（`tools/space_usage.py:47`），HTTP 侧馆藏报告要求管理员（`routers/insights.py:44`） | 事实 | 学生可在对话中触发全表聚合；若这是产品设计，应明确，否则是权限绕过 | 明确“读者可问摘要/管理员可重算”的边界；至少加限流与结果缓存 |
| P2-5 | `web_search` 开关只注入授权提示（`backend/app/services/agent_service.py:262`），工具始终全量绑定（`backend/app/tools/registry.py:40`），工具内部没有开关判断 | 事实 | 用户关闭联网后模型仍可能调用联网搜索/抓取；产生费用并发送查询到外部 | 在工具入口检查本轮 `web_search` 授权；关闭时不绑定工具或直接返回“未授权” |
| P2-6 | 知识库列表需登录，但详情对游客开放（`backend/app/routers/knowledge.py:57` vs `:131`）；游客可枚举整数 id 读取 PDF 正文 | 事实/条件 | 若知识库包含仅内部可读的 PDF，则构成信息暴露；若全部内容允许公开，则为设计 | 明确知识可见性（public/admin）并给详情加同一策略；补策略测试 |
| P2-7 | 向量化失败仍返回 2xx：知识创建 201（`backend/app/routers/knowledge.py:162`）、规章重建 200（`routers/regulations.py:286`）；知识更新失败却抛 500 | 事实 | 调用方看到成功但条目检索不到；同一语义在不同端点行为不一致 | 统一“部分成功”契约：返回 `failed` 计数 + 非 2xx（全失败）或 207；前端明确展示 |
| P2-8 | 内部异常文本直接回传：知识更新/删除/重建（`backend/app/routers/knowledge.py:214`）、特藏检索/抽取（`routers/special_collection.py:148/546`）、空间分析（`routers/space.py:131`） | 事实 | 可能泄露文件路径、上游地址、SQL 细节 | 复用 chat 的错误编号模式：日志记全文，客户端只拿通用提示 + ref |
| P2-9 | 规模性能：图谱 `top_subjects` 实测 501ms（`backend/app/services/special_collection_service.py:462`）；社区每次请求全量嵌入（`routers/community.py:45`、`services/interest_graph_service.py:240`）；推荐分类别名仍是英文（`tools/book_recommend.py:19`）；OPAC 最多 7 策略 ×15 秒（`services/catalog_service.py:157`） | 事实/推断 | 410 万边时图谱统计约 5–11 秒；1000 用户时社群页数秒；在线模式可能超过 120 秒流超时；推荐长期只抽低 id 书 | 复合索引/缓存统计；持久化或版本化画像/社群；分类映射中图法；在线检索加总预算与并发/缓存 |
| P2-10 | 对话历史读取后事务跨整个 120 秒流（`backend/app/routers/chat.py:309`、`:387`）；会话列表与消息读取无分页（`:540`）；历史只有条数上限，无字符预算 | 事实/推断 | WAL 读事务长期钉住快照，阻碍 checkpoint；长会话返回体无界 | 读完历史立即结束事务；加字符预算；会话/消息分页 |
| P2-11 | 前端列表可达性：活动固定 50 条无翻页（`frontend/src/views/ActivityCenterView.vue:206`）；规章固定 20 条未使用 total（`views/RegulationView.vue:66`）；图书只有上一页/下一页（`views/BookSearchView.vue:230`）；筛选状态不写 URL | 事实 | 超出部分不可达；刷新/分享丢条件 | 抽共享分页组件；把筛选/分页同步到 URL（书籍页已有纯函数可复用） |
| P2-12 | 可访问性/暗色：隐藏侧栏只 `translateX`，仍可 Tab 聚焦（`components/layout/SideBar.vue:212`）；自建弹窗无焦点陷阱/Esc（`components/knowledge/WechatImportDialog.vue:13`）；卡片只能鼠标（`views/ActivityCenterView.vue:473`）；暗色 `pre` 硬编码浅底（`views/SpaceView.vue:486`），实测对比 1.03:1；主色按钮 3.68:1（`src/style.css:109`） | 事实 | 键盘/读屏用户无法操作；暗色下数据依据几乎不可读；主色小字低于 WCAG AA | 统一用 `BaseModal` 并加焦点陷阱；隐藏侧栏加 `inert/aria-hidden`；卡片补 `role/tabindex/keydown`；暗色改用 token；提高对比度 |
| P2-13 | 前端 bundle：`highlight.js` 全量引入（`frontend/src/utils/markdown.js:2`），构建出 1,015 KB Markdown chunk；特藏 chunk 472 KB | 事实 | `/chat` 首屏承担全量语法高亮，移动端白屏时间变长（推断） | 只注册常用语言（`highlight.js/lib/core`）；按需加载 AntV G6；设置 chunk 预算 |
| P2-14 | 可观测性：健康检查只返回静态 JSON（`backend/app/routers/health.py:8`）；无请求 ID、指标、审计、LLM/搜索成本追踪；后台任务失败只进日志；前端概览请求失败被静默吞掉（`KnowledgeManageView.vue:88`） | 事实 | 进程活着但 DB/Chroma/Ollama 挂了仍显示健康；无法定位慢请求与费用异常 | 加 `/ready` 深度检查；结构化日志 + request_id；核心指标与管理员审计；AI 成本计数 |
| P2-15 | 工程保障：无 CI；Python 27 个直接依赖全部 `>=`、0 个 `==`；无 SCA；`npm ci` 文档冲突；工作区 106 个未提交文件，`knowledgeMeta.js`、`test_knowledge.py` 未跟踪；无 LICENSE | 事实 | 依赖漂移、回归只能靠人工；按暂存内容提交会缺文件、构建/计数失败 | 引入锁定与 SCA；把 `start.py --check` 接入 CI；提交/清理工作区；发布前打 tag；补 LICENSE |
| P2-16 | 特藏更新先删三元组并提交，再建索引；索引失败则图谱已空（`backend/app/routers/special_collection.py:418/421/424`） | 事实 | 内容已保存但图谱被清空，只能重抽；错误提示只提“索引未被破坏” | 先建新向量，再在同一逻辑操作中替换/删除旧图谱；失败可回滚或标记待重建 |
| P2-17 | 向量/SQLite 漂移：实测特藏 10,616 个向量对应 10,497 行，115 个 `entry_id` 不在 SQLite；语义检索直接返回 Chroma 文档（`backend/app/services/special_collection_service.py:198`） | 事实 | 已删除条目的标题/正文仍可能出现在语义检索结果里 | 增加对账/清理任务；删除路径统一清向量；检索结果按 SQLite 存在性过滤 |
| P2-18 | 教师角色后端可建（`backend/app/schemas/admin.py:12`），前端角色下拉只有 student/admin（`AdminDashboard.vue:529`）；重置密码框是 `type="text"`（同文件 `:568`） | 事实 | 管理员无法通过 UI 创建教师账号；新密码明文显示 | 补 teacher 选项与生命周期文案；改为 `type=password` 并加确认 |
| P2-19 | 文档漂移：端点表 103 vs 正文/代码 105；`student2` 资料不符；PDF 来源；npm ci；默认口令；ADMIN_AI_LIMIT 覆盖范围；backend README 38/40；`.env.example` setdefault 描述 | 事实 | 新人按文档操作会踩坑；check_docs 全绿给人“文档没问题”的错觉 | 修文档并把端点分项表纳入自动校验；把默认口令从文档移除；补“部署后必改密”章节 |
| P2-20 | 测试写共享 checkpoint：`CHECKPOINT_DB_PATH` 固定（`backend/app/config.py:67`），conftest 只隔离 `DATABASE_URL`/`CHROMA_PERSIST_DIR`（`tests/conftest.py:54`）；`checkpoint_service.py:46` 打开固定路径。本次 pytest 后 `checkpoints.db` mtime 20:17，`library.db` 仍 19:02 | 事实 | 测试改写开发/生产共用会话状态；测试不再严格隔离；uploads 同样未隔离 | 为 checkpoint/uploads 加环境变量覆盖，在 conftest import config 前强制指向测试目录；加路径断言；清理 `.pytest` 残留 |
| P2-21 | `TOOL_META` 无真实守卫：`tests/test_feedback_and_registry.py:57` docstring 声称守住前端 `toolMeta.js`，实际只断言后端工具名；`tests/test_prompts.py:156` 只断言数量 16；全仓没有测试读取该文件 | 事实 | 新增/改名工具时前端可能静默显示原始名称 | 加“后端工具名集合 == TOOL_META 键集合”的断言；断言每个工具出现在速查表 |

### P3

| 编号 | 问题与证据 | 性质 | 影响 | 建议 |
|---|---|---|---|---|
| P3-1 | 工具结果状态恒为 `done`（`backend/app/routers/chat.py:435`），工具异常只把文本写成 `Error:` | 事实 | 前端时间线把失败工具显示成成功 | 根据 `on_tool_error` 发 `status="error"` |
| P3-2 | 共享 Ollama 客户端缓存无锁，温度变化时互相顶掉（`backend/app/services/document_service.py:222`） | 推断 | 并发整理/AIGC 时可能拿到错误温度的实例 | 加锁或按温度分桶缓存 |
| P3-3 | 导入器在 async 路径做同步 xlsx 解析，先删后插非原子（`backend/app/services/space_service.py:797`） | 事实 | 目前仅 CLI 调用；接端点会阻塞事件循环；插入失败留下空表 | 导入全程 `to_thread`；用临时表/事务替换 |
| P3-4 | Swagger 默认公开（`backend/app/main.py:116`），start.py 还主动打印 `/docs` | 事实 | 匿名可获取全部端点与 schema | 生产关闭 docs 或加管理员保护 |
| P3-5 | 附件全局字典、不绑定主体（`backend/app/services/attachment_service.py:52`）；游客 `guest-` 会话 ID 可碰撞（`routers/chat.py:41`）；学者档案端点无认证依赖（`routers/special_collection.py:514`） | 事实 | 全局 32 条附件可被他人挤占；同 sid 游客可能共享 checkpoint；该端点无法限流/审计 | 附件绑定用户/会话；游客 ID 加随机性；补认证依赖 |
| P3-6 | 图书列表 `ORDER BY title` 无 id 次序（`backend/app/routers/books.py:92`） | 事实 | 同名书深分页可能重复/遗漏 | 加 `id` 作为第二排序键 |
| P3-7 | 巨型 SFC：Activity 1298 行、Special 1268、Knowledge 1085、Insights 1066；Special 有重复 `.pager` 与迁 AntV G6 后的死样式；AppIcon 仍是 570 行 `v-if` 链 | 事实 | 改动成本高、样式漂移；图标名错误不报错 | 拆 composable/子组件；删死样式；图标表驱动 |
| P3-8 | 部分动画/流式内容缺 `prefers-reduced-motion` 与 `aria-live`（`src/style.css:207`、`components/chat/ChatBubble.vue:168`） | 事实 | 读屏听不到流式回答；动效敏感用户无法降低动画 | 给流式容器加 `aria-live="polite"`；补 reduced-motion |
| P3-9 | 备份未包含 `.env`（`DEPLOY.md:362`）；systemd 无 `NoNewPrivileges`/资源限制/健康检查（`DEPLOY.md:333`） | 事实 | 恢复后配置丢失；进程权限与资源无约束 | 备份配置（离线加密）；补 systemd hardening 与 watchdog |
| P3-10 | 测试缺口/残留：PDF `source="pdf"`、管理端分页、登录限流、孤儿向量、主要页面渲染均无回归；无 coverage/E2E/压测/安全测试；`check_docs` 不校验 README 分项表；`backend/data/.pytest` 42 MB、27 个 PID 目录；`test_analysis.py:360` 接受 200/404；无 LICENSE；无 `LOG_LEVEL`；`verify_graph_render.mjs:40` 硬编码画布 | 事实 | 已知缺陷不会被现有 823 个测试拦住；文档表错误可继续通过；临时目录累积 | 为每个 P1/P2 修复补断言；加覆盖率门槛；扩展 verify/check_docs；清理残留；补 LICENSE 与日志级别 |
| P3-11 | 社区撮合返回他人姓名/院系/专业/共同兴趣（`backend/app/services/interest_graph_service.py:292`），而 `routers/community.py` 注释称含院系与兴趣的图谱仅管理员可见 | 事实/政策 | 若未告知或未授权，存在隐私争议；若产品明确为“学习伙伴撮合”，则需隐私说明 | 明确产品政策与同意机制；最小化字段；加开关 |
| P3-12 | 上传在 multipart 解析后才检查大小（`backend/app/routers/chat.py:235`），但生产 Nginx 设了 60 MB；后端默认绑 127.0.0.1 | 事实/条件 | 直连后端时大文件可打满磁盘；经 Nginx 时受 60 MB 限制 | 在 ASGI/Nginx 层加全局 body 限制；附件目录配额 |
| P3-13 | 特藏导入端点存在但前端无调用（`frontend/src/api/specialCollection.js:6`、`backend/app/routers/special_collection.py:341`） | 事实 | 后端能力用户够不着；空状态文案没有对应按钮 | 要么补 UI，要么删除端点与文案 |
| P3-14 | 运行日志中 `GET /knowledge/stats` 连续 422；前端概览失败被静默吞掉（`KnowledgeManageView.vue:88`） | 事实/推断 | 可能是未重载旧进程；概览条无声消失 | 重启确认；前端区分“无数据”和“加载失败”；把 422 打进可观测性 |
| P3-15 | 向量格式：knowledge/regulations 仍全为 v0 分块，而当前 `VECTORIZATION_VERSION_CURRENT=1` | 事实/待确认 | 若预期升级，则未迁移；若不预期，文档需说明 | 明确是否执行 upgrade；在管理端显示版本分布 |

---

## 6. 优化方向：收益、成本、风险

成本为粗略人日估算，按单人熟悉该代码库计。

| 方向 | 主要动作 | 收益 | 成本 | 风险 |
|---|---|---|---|---|
| 凭据与账号安全 | 轮换/吊销 Key、清理历史；强制改密；登录限流；Token 版本；TLS/安全头 | 消除接管与盗刷；满足基本上线安全 | 2–4 人日 | 历史改写破坏克隆；用户改密摩擦；TLS 配置错误导致不可用 |
| 长任务后台化 | 任务表 + 单进程 worker + `202/job_id` + 进度/取消；前端轮询 | 消除网关超时、重复计费、半成品；可观测 | 5–10 人日 | 任务状态一致性、进程重启恢复、并发控制复杂度 |
| 搜索与数据层 | FTS5/trigram、复合索引、去掉无条件 COUNT、缓存、游标分页 | 45 万册检索从 1.5 秒降到数百毫秒；降低 CPU DoS | 5–10 人日 | 索引迁移/回填时间；FTS 与中文分词效果需评估 |
| 前端管理/可访问性 | 管理端搜索分页；共享分页组件；Modal 焦点陷阱；键盘卡片；暗色 token；拆 bundle | 管理端真正可用；达到基本无障碍 | 8–12 人日 | 大范围 UI 回归；需要视觉/E2E 守卫 |
| 数据一致性 | 删除/重建顺序；Chroma↔SQLite 对账；孤儿向量清理；失败不缓存 | 避免“已删还能搜到”“失败显示成功” | 3–5 人日 | 清理误删；必须先备份；需要幂等脚本 |
| 可观测性 | `/ready` 深度检查、request_id、核心指标、审计、LLM/搜索成本 | 故障可发现、费用可追踪、责任可追溯 | 3–6 人日 | 指标噪音、日志成本、埋点侵入业务 |
| 工程质量 | CI、Python 锁文件/哈希、SCA、覆盖率、E2E、压测 | 防回归、依赖可复现、发布可预期 | 3–5 人日 | CI 维护成本；检查变慢；需要处理既有告警 |
| 部署与灾备 | TLS/HSTS/CSP；sqlite backup/停服快照；恢复演练；systemd hardening | 可安全公开；灾难可恢复 | 2–4 人日 | 恢复演练需要停机窗口；证书与代理配置风险 |

---

## 7. 行动计划

### 短期（0–72 小时，先止血）

1. **轮换 Bocha Key**，吊销旧 DeepSeek Key；确认 `.env`、服务器环境变量、本地脚本都不再使用历史值；用掩码扫描确认历史不再出现完整 Key。
   - 验收：供应商控制台显示旧 Key 已禁用；历史扫描无完整密钥。
2. **生产禁用演示账号**：不要按 DEPLOY 直接使用 `admin/123456`；首次启动强制设置管理员密码；文档删除默认口令；增加登录限流。
   - 验收：新部署不存在 `123456`；连续失败登录返回 429。
3. **改备份流程**：停服或 `sqlite3 .backup`；Chroma 静止快照；把 `.env` 纳入离线备份；做一次恢复演练。
   - 验收：恢复后 `/health`、登录、检索、图谱均正常；`PRAGMA integrity_check` 通过。
4. **修复活动时区**：统一存 UTC 或统一用本地时间比较；补跨日/边界测试；评估存量数据迁移。
   - 验收：本地 09:00/15:00/23:30 的活动在正确时段进入 upcoming/ongoing/past。
5. **修复测试路径隔离**：`CHECKPOINT_DB_PATH`、`UPLOAD_DIR` 可配置并在 conftest 强制重定向；加路径断言；清理 42 MB `.pytest` 残留。
6. **清理发布状态**：提交 `knowledgeMeta.js`、`test_knowledge.py` 等未跟踪文件；统一暂存/工作区；打发布 tag。
7. **Nginx 加 TLS 与安全头**；生产关闭 `/docs` 或加保护。

### 中期（1–2 周，消除主要 P1）

1. 建立后台任务框架，迁移特藏 graph rebuild/reindex、活动 batch refine、官网同步、知识库全量重建；提供任务列表、进度、取消、失败重试；前端显示进度。
2. 管理端图书列表加 `q/category/page/size/total` 与错误提示；补前端分页。
3. AI 解读失败不缓存；RAG 全集合失败返回显式错误；特藏更新改成“先建后删/可回滚”；补测试。
4. 登录限流 + 虚拟 bcrypt；JWT 加 `token_version`；补自助改密。
5. 清理 115 个孤儿特藏向量；建立定期对账脚本；备份后再清理。
6. 修复 PDF `source="pdf"`、活动 `end_at` 兜底、`exclude_none` 更新语义、管理员 AI 限流缺口；每项补回归测试。
7. 补 `TOOL_META` 真实守卫；修正文档中 npm ci、默认口令、端点分项表、student2、PDF 来源、38/40、setdefault。
8. 补 LICENSE、`LOG_LEVEL`、测试临时目录清理。

### 中期（1–2 个月，规模与体验）

1. 图书检索 FTS5/trigram + 关键词拆词 + 可选 COUNT + 游标分页；补 `author`/图谱复合索引；为 graph stats、社区画像加缓存/版本失效。
2. 前端：共享分页与 URL 状态；Modal 焦点陷阱；隐藏侧栏 `inert`；键盘卡片；暗色 token 与对比度；`aria-live`/reduced-motion；拆分 highlight.js 语言包。
3. 可观测性：`/ready` 检查 DB/Chroma/Ollama；请求 ID；延迟/错误/LLM 成本指标；管理员操作审计；告警规则。
4. 工程：CI 跑 ruff/pytest/check_docs/前端 verify/build；Python 锁文件与 SCA；覆盖率门槛；Playwright 覆盖聊天、管理、知识库、特藏。
5. 部署：systemd hardening、资源限制、证书续期、恢复演练制度化。

### 长期（3–6 个月，架构演进）

1. 拆分巨型 router/service/view；把知识 PDF 流水线、特藏重建、活动整理移入任务服务层。
2. 如果真实并发超过单进程能力：先换 Postgres/共享限流，再引入队列与多 worker；不要在 SQLite + 嵌入式 Chroma 上直接加 worker。
3. 建立数据保留/删除策略、隐私告知与社区撮合授权；对知识库公开范围做产品决策。
4. 做 45 万册/410 万行/1000 用户压测与容量规划；建立 SLO 与错误预算。
5. 定期渗透测试与依赖审计；把 P0/P1 验收项固化为发布门禁。

---

## 8. 待确认

1. **Gitee 仓库可见性与历史克隆数量**：决定 P0-1 的暴露范围。
2. **历史 DeepSeek Key 是否仍有效**：当前 `.env` 已不同，但不能据此认定旧 Key 已吊销。
3. **Bocha Key 是否仍有效**：指纹一致只能证明“未轮换”，不能证明账号未被停用。
4. **npm/pip 依赖的 CVE 状态**：本次 `npm audit` 因 `ECONNRESET` 失败，`pip-audit` 未安装。
5. **知识库内容是否全部允许公开**：若允许，`GET /knowledge/{id}` 对游客开放是设计；若不允许，则是 P2 数据暴露。
6. **社区学习伙伴撮合的隐私边界**：向登录用户展示他人姓名/院系/专业/兴趣，是否已取得同意或属于产品预期。
7. **空间数据中的 8 位标识是否为合成值**：数据呈现大量复用，符合“匿名占位值”特征，但无法证明不含真实学号；需数据提供方确认。
8. **`GET /knowledge/stats` 连续 422 的原因**：日志时间与代码修改时间接近，疑似旧进程未重载；重启后复核。
9. **`wechat/api.py` 是否对真实公众号接口验证过**：AGENTS 明确说从未验证；上线前必须实测。
10. **备份恢复演练**：当前没有“从备份成功恢复”的记录。
11. **`npm ci` 在本机是否确实因 `EALLOWREMOTE` 失败**：静态证据（npm 12.0.2、锁文件 114 个 npmmirror URL）与 AGENTS 描述一致，但为避免破坏 `node_modules` 未执行裸 `npm ci`。
12. **当前 115 个孤儿向量的来源**：演示重置残留，还是删除路径历史缺陷；清理前需确认。
13. **活动时区问题的存量数据范围**：有多少条活动按本地时间入库，是否需要统一迁移。
14. **测试是否曾对共享 checkout 运行**：若 CI/开发机在共享目录跑测试，checkpoint 污染影响更大。
15. **TLS 是否由外层代理终止**：决定 P1-8 的实际风险。

---

## 9. 证据附录

### 9.1 实测数据

| 指标 | 数值 |
|---|---|
| `books` | 453,255 |
| `knowledge_triples` | 403,210 |
| `special_collection_items` | 10,497 |
| `gate_accesses` | 165,656 |
| `seat_reservations` | 49,466 |
| `exam_prep_registrations` | 17,670 |
| `users` | 63 |
| `knowledge_entries` | 11 |
| `regulations` | 8 |
| Chroma knowledge | 19 向量 / 11 entry_id，全部 v0 |
| Chroma regulations | 10 向量 / 8 entry_id，全部 v0 |
| Chroma special | 10,616 向量 / 10,612 unique entry_id；115 个 orphan（10498–10612） |
| 图书检索 `q=三体` | 首页 1.52 秒 + COUNT 0.163 秒 |
| 图书检索 `q=文学` | 首页 2.5 毫秒（数据相关）；offset 10000 约 1.4 秒 |
| 分类查询 | COUNT 2.4 毫秒；首页 55 毫秒 |
| 图谱 top_subjects | 501 毫秒 |
| 图谱 by_predicate | 16 毫秒 |
| 前端 dist | 约 2.1 MB |
| Markdown chunk | 1,015.47 KB（gzip 350.81 KB） |
| 特藏 chunk | 471.62 KB（gzip 150.22 KB） |
| 暗色 `pre` 对比度 | 1.03:1 |
| 主色按钮对比度 | 3.68:1 |
| 主色在深色 surface | 3.98:1 |

### 9.2 关键命令

```bash
cd backend
.venv/Scripts/python.exe -m ruff check
.venv/Scripts/python.exe -m ruff format --check
LATEST_NEWS_SYNC_ENABLED=0 DEEPSEEK_FETCH_ENABLED=0 .venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe scripts/check_docs.py
.venv/Scripts/python.exe scripts/check_docs.py --selftest

cd ../frontend
npm run format:check
npm run verify
npm run build
```

### 9.3 密钥泄露检查

- 历史文件：`git show 879ee09:backend/.env.example`
- 当前配置：`backend/.env`（未在报告中输出完整值）
- 比对方式：SHA-256 前 8 位；Bocha 历史值与当前值一致。
- `SECRET_KEY` 历史值已被 `backend/app/config.py:353` 黑名单拒绝启动；API Key 没有同等保护。

### 9.4 活动时区复现

- 前端提交：`datetime-local` 得到 `2026-10-21T15:00`，Pydantic 解析为 naive 15:00。
- SQLAlchemy SQLite 绑定：aware UTC 12:21 绑定为 `2026-10-21 12:21:00`；naive local 20:21 绑定为 `2026-10-21 20:21:00`。
- 因此 `start_at <= datetime.now(UTC)` 对本地 15:00 的活动在本地 20:21 仍为假，分类为 upcoming。

---

## 10. 结论

项目的功能完整度、测试基线、文档纪律和安全基础明显高于一般课程/竞赛项目，尤其是对话流式收口、游客隔离、RAG 顺序、SSRF 防护、测试隔离（业务库/向量库）和前端图谱守卫，值得保留。

但当前最需要做的不是继续加功能，而是先处理“会泄露、会失控、会静默错”的问题：

- P0：历史 API Key、默认管理员口令；
- P1：长任务、备份、管理端检索、AI 失败缓存、RAG 静默降级、认证、TLS、活动时区；
- P2：测试 checkpoint 隔离、TOOL_META 守卫、孤儿向量、文档漂移。

完成这些之后，再谈 45 万册规模下的搜索索引、前端体验和可观测性，投入产出比最高。

本次审查未修改任何代码、配置或数据；以上结论来自源码、文档、只读数据库/向量库查询、git 历史掩码检查，以及本地隔离测试与构建。

# AGENTS.md

本仓库 AI 编码助手的唯一事实源。其余文档面向人类读者：
[`README.md`](README.md)（总览）、[`DEPLOY.md`](DEPLOY.md)（部署）、
[`TEST_PLAN.md`](TEST_PLAN.md)（验收测试）、[`backend/README.md`](backend/README.md)（后端细节）。

---

## 0. 动手前必读

这六条是本项目最贵、最容易踩的坑。**违反它们不会报错，只会静默出错。**

1. **`HF_HOME` 只能在 `app/config.py` 里设置。** `huggingface_hub` 在自身 import 时
   就把缓存路径固化成 `constants.HF_HUB_CACHE`，之后再设环境变量**完全无效**。
   详见「技术陷阱 · 模型与下载」。
2. **任何在整表上做 Python 循环的代码，都必须在 45 万行规模上验证。**
   本项目已有 453,233 册馆藏。历史上一次「把 `books` 全表读进内存」的分析
   实例化了 45 万个 ORM 对象（约 3 GB），十几分钟不结束，并**长时间持锁使整个数据库不可用**
   （连 `SELECT users` 都失败）。聚合请下推到 SQL。
3. **不要在 GET 里隐式写库。** 一次全量重算属于破坏性操作，必须由显式 POST 或按钮触发。
4. **接入点只有一个。** 索引入口是 `RAGService.replace_entry_vectors()`（先算嵌入再删旧向量）；
   编号匹配是 `common.identifier_conditions()`；架位格式化是 `format_location()`。
   绕开它们就会重现「索引静默丢失」「索书号搜不到」这类已修复的缺陷。
5. **绝不用 PowerShell 往返 UTF-8 文件**（`Get-Content -Raw` + `Set-Content`/`WriteAllText`）。
   本机控制台代码页是 GBK，中文会被读成 GBK 再写成 UTF-8，产生乱码。用编辑工具或 Python。
6. **改工具集合要同步三处**，否则功能会静默失效：`registry.py`、
   `app/prompts/chat_prompt.py` 的 `TOOL_GUIDANCE`、前端 `ToolCallCard.vue` 的 `TOOL_META`。

---

## 0.5 运行与初始化（`start.py` / `init_demo.py`）

```bash
python start.py                 # 一键：检查环境 -> 装依赖 -> 建数据 -> 起前后端
python start.py --full          # 数据用完整档（另加约 410 万行真实开放数据）
cd backend
.venv/Scripts/python.exe scripts/init_demo.py          # 只建数据，轻量档
.venv/Scripts/python.exe scripts/init_demo.py --full   # 只建数据，完整档
```

- **「脚本说成功」和「页面上有东西」是两件事。** `init_demo.py` 结束时逐项核对
  22 个功能是否真的有数据（表名 + 门槛写在一张表里）。
  这一层不是装饰：所有播种脚本都是**同步语义**，一次语料调整就可能清空某张表，
  而它们照常退出 0。
- **`sqlite_path()` 是取数据库路径的唯一入口，不要拼 `data/library.db`。**
  引擎读的是 `DATABASE_URL`，它可以被覆盖（测试、临时库）。
  写库走 `DATABASE_URL`、读参考数据走硬编码路径的错配，后果是：
  要么 `FOREIGN KEY constraint failed`，要么更糟 —— 凑巧存在同名 id，
  于是静默生成指向**错误书籍**的借阅记录。
  `seed_demo.py` / `generate_demo_data.py` / `verify_demo_seed.py` 都改过了。
- **演示数据之间是有依赖顺序的**，写错了会静默出问题：
  `seed_data.py` -> Wikidata 语料 -> 开放数据（`--full`）-> `seed_demo.py`。
  虚拟用户的借阅要落在真实馆藏上，所以开放数据必须先导。
- **偏好标签派生自借阅，而借阅落在 `books.category` 上。** 真实馆藏有中文类目，
  派生出的标签能命中社群主题；轻量档只有 22 册示例书、派生出来的是
  `technology` / `science` / `art` 这类英文类目 —— **六个社群主题一个都匹配不上，
  `community_members` 为 0**，而播种脚本正常退出 0。
  所以 `seed_theme_interests()` 会在 `seed_communities()` **之前**给演示用户写上
  主题兴趣标签（这些用户本来就是合成的，指定兴趣属于设计演示数据）。
  顺序有测试锁住：写反了等于没做。
- **轻量档与完整档的门槛要分开写。** 空间类数据（座位/研讨室/门禁/入馆/备考）
  只来自开放数据导入，轻量档本来就没有。把它们写成「至少 1 条」会让轻量档一跑完
  就报一堆红字 —— **红字会淹没真正的问题**。但也不能不检查：
  完整档下它们必须达标，否则「导入了但一条没进去」就没人发现。
- **Vite 默认绑 `localhost`，本机解析到 IPv6 的 `::1`。** 就绪检查写
  `http://127.0.0.1:5173` 会**永远等不到** —— 前端明明跑着，脚本却报「没就绪」。
  现在 `start.py` 显式传 `--host 127.0.0.1`，并且就绪检查逐个试
  `127.0.0.1` / `[::1]` / `localhost` 三个地址（解析顺序因机器而异，不能假设）。
- **`npm ci` 必须带 `--allow-remote=all`**（见「前端」一节的说明），
  `start.py` 里已经带上。

### 踩过的三个工具坑

- **`Select-Object -First N` 会提前终止上游进程。**
  用它截取 `init_demo.py` 的输出时，PowerShell 拿到 N 行就把 python 杀掉，
  表现成「脚本跑到一半崩了」。要看完整输出用 `-Last N`，不要用 `-First`。
- **批量改代码的脚本，匹配模式要先数命中次数。**
  写补丁给 `FEATURES` 表的每行加 `, False)` 时，模式 `("...",),` 同时命中了
  `stage_vectors` 里的接口元组，把它们变成了三元组，直到运行才炸
  `too many values to unpack`。**补丁脚本必须先断言命中数量**再改。
- **不要靠控制台显示来读中文。** 本机控制台是 GBK，`## 快速启动` 和
  `## 快速开始` 渲染出来一模一样，我因此按错误的锚点找了一轮。
  比对中文要用 `repr()` 或码点（`hex(ord(c))`）。

---

## 1. 命令

虚拟环境在 **`backend/.venv`**（不在项目根目录）。

**必须用 `.venv/Scripts/python.exe`，不要用 `py` 或裸 `python`。**
`.venv/pyvenv.cfg` 是 `include-system-site-packages = false`，用系统解释器会直接
`ModuleNotFoundError: No module named 'dotenv'`。

```bash
# 后端
cd backend
.venv/Scripts/python.exe run.py                        # Windows：API 服务 127.0.0.1:8000
.venv/bin/python run.py                                # Linux/macOS
.venv/Scripts/python.exe seed_data.py                  # 示例数据（不需要 Ollama）
.venv/Scripts/python.exe scripts/seed_demo.py          # 把每个功能都填满演示数据
.venv/Scripts/python.exe scripts/seed_demo.py --reset  # 只删演示数据
.venv/Scripts/python.exe -m pytest -q                  # 全部离线测试
.venv/Scripts/python.exe -m ruff check                 # 静态检查（app + tests）
.venv/Scripts/python.exe -m ruff format --check        # 格式检查

# 前端（npm，已用 packageManager 固定版本；不要用 pnpm）
cd frontend
npm ci && npm run dev     # Vite 开发服务器 localhost:5173
npm run build             # 生产构建
npm run format            # Prettier

# 可选：本地模型，仅 LLM_PROVIDER=ollama 与嵌入/重排需要
cd backend && .venv/Scripts/python.exe pull_models.py

# 可选：导入图书馆开放数据（见第 6 节）
cd backend
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars
```

```bash
# 文档里的计数（工具数/端点数/表数/测试数）与实际代码核对 —— 见第 8 节
.venv/Scripts/python.exe scripts/check_docs.py
```

> 计数**曾经**靠人工同步，漂移过多次。现在由 `scripts/check_docs.py` 检查，
> CI 也会跑 —— 不要再手工搜替换。

---

## 2. 架构与入口

- **后端**：FastAPI → 服务层 → LangGraph ReAct Agent（`langchain.agents.create_agent`）
  → 对话模型 + **15 个工具** + ChromaDB RAG。
- **对话 Provider**（`LLM_PROVIDER`）：`deepseek`（默认，在线 API，需 `DEEPSEEK_API_KEY`）
  或 `ollama`（本地离线开发）。构建于 `app/services/llm_factory.py`。
- **前端**：Vue 3 SPA + Pinia + Vue Router。对话页用原生 `fetch` + `ReadableStream`
  处理 SSE；其余页面用 Axios。
- **存储**：SQLite（业务数据，**29 张表**）+ ChromaDB（向量）。
  Collection：`knowledge_entries`、`book_info`、`regulations`、`faq`、`special_collections`。
  **SQLite 是唯一支持的数据库**，其他方言导入即报错（设计如此）。
- **检查点**：`AsyncSqliteSaver` 落在 `data/checkpoints.db`。
  每轮对话结束由 `AgentService.clear_session_state()` 清理 ——
  **失败路径与游客路径同样要清理**。早期版本只在成功路径清理，
  失败后下一轮会把同一段历史重复追加。
- **RAG 流程**：入库 → `RecursiveCharacterTextSplitter(500/100)` → `bge-m3`（Ollama）嵌入
  → ChromaDB。查询 → 嵌入 → 检索（top_k=10）→ `bge-reranker-v2-m3` 重排 → top 5 → LLM 上下文。

---

## 3. 权限与认证

- **游客模式**：未登录可浏览图书、规章、特藏并体验对话。**不持久化** ——
  游客回合的 checkpoint 与登录用户一样在回合结束时清理。这类端点用 `get_optional_user`。
- **`get_optional_user` 区分「无 token」与「坏 token」**：真正缺失凭据是游客，
  但存在且无效的凭据必须抛 401。静默降级曾导致 `/chat/messages` 返回 200 却丢弃所有消息。
- **会话 ID 有校验与命名空间**：`POST /chat/messages` 要求 `^[A-Za-z0-9_-]{8,64}$`，
  游客必须用前端的 `guest-…` 前缀，LangGraph 的 `thread_id` 是 `guest:<sid>` 或
  `user:<id>:<sid>`。曾经游客能拿别人的会话 UUID 往那段对话里写。
- **登录协议**：`OAuth2PasswordRequestForm`（`multipart/form-data`），**不是 JSON**。
- **对话有限流**（`app/utils/rate_limit.py`）：`/chat/messages` 对游客开放是有意的产品
  设计，但每条消息都会真实调用 DeepSeek 并计费 —— 没有限流时任何人都能匿名刷接口把额度
  烧光。游客按 **IP**（不能用 `session_id`：客户端自带、可随手换，等于没限流）、
  登录用户按**账号**，内存滑动窗口（游客 10 分钟 20 条 / 用户 60 条），超限返回 429 + `Retry-After`。
  **内存实现的前提是单进程**（本项目本就单进程：SQLite 单写者 + 嵌入式 ChromaDB）。
  将来若加 worker，必须先把这个计数换成共享存储。
  **游客 IP 的取值不能直接用 `request.client.host`。** 放在反向代理后面时它是代理的地址，
  于是**所有游客共用一个桶**，20 条/10 分钟会变成全站配额 —— 这个缺陷真实存在过。
  现在 `_guest_ip` 只在**对端 IP 命中 `TRUSTED_PROXY_IPS`** 时才读
  `X-Forwarded-For`，并从**右往左**取第一个非代理地址（代理是追加写，右侧最近可信）；
  链里有格式错误的值就回退到对端地址（失败时收紧而不是放宽）。
  **`TRUSTED_PROXY_IPS` 默认为空 = 完全忽略转发头**，这是安全的默认值；
  直连部署不要设它。将来若改成「无条件信任 XFF」，任何人都能伪造 IP 绕过限流。
- **管理员**：`require_admin` 依赖检查 `user.role == "admin"`。

---

## 4. Agent 工作流

- **人格 = 系统提示词。** 每个人格编译自己的 LangGraph 图
  （`AgentService._agents`，以人格为键），共享模型、工具、checkpointer 与 store。
  人格决定身份与语气，所以属于系统提示词，而不是每轮重新解释一遍。
  人格块**前置**，使基础提示词的接地与引用规则在冲突时仍然优先。
- **生命周期块每轮注入。** 与读者画像（仅在推荐类问题注入）不同，
  `build_lifecycle_block(stage_for_user(user))` 在**每一轮**都前置：新生的服务重点
  对普通提问同样适用。`User.grade` 同时接受入学年份（`2024`、`2024级`、`24`）与标签（`大三`、`研一`、`校友`）。
- **记忆工具自己落库。** `remember_user_preference` 与 `log_recommendation_feedback`
  在工具内部直接写数据库。**不要**在 router 里重新引入按工具名拦截的间接层。
- **推荐闭环**：`recommend_books` 写 `RecommendationRecord`；
  `log_recommendation_feedback` 用 `book_title` 匹配最近 20 条记录（`RECENT_RECORDS_LIMIT`）。
- **提示词构建**：`CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE`，个性化问题前再拼读者画像块。
  字面标记 `[读者画像 — 用于个性化推荐]` 与 `[用户当前问题]` 在 `agent_service.py`
  和提示词里两处匹配 —— 改动必须同步。
- **工具定义**在 `backend/app/tools/`，注册在 `registry.py`。
  模型可见的名字就是**函数名**（`@tool` 由函数名推导 `tool.name`）。
  增删工具需同步三处：`registry.py`、`chat_prompt.py` 的 `TOOL_GUIDANCE`、
  前端 `ToolCallCard.vue` 的 `TOOL_META`。
  `tests/test_feedback_and_registry.py` 断言工具集合以防漂移，
  **并断言每个已注册工具都出现在 `TOOL_GUIDANCE` 里**（模型没被告知的工具永远不会被调用）。

---

## 5. 扩展功能三层（大赛范围）

**Tier 1**

- 阅读推广智能体 —— `generate_reading_promotion`、`app/services/promotion_service.py`
- 兴趣图谱与学习社群 —— `app/services/interest_graph_service.py`
- 全生命周期服务 —— `app/services/lifecycle_service.py`
- 虚拟馆员人格 —— `app/prompts/persona.py`

**空间维度（大赛四大维度之一）**

- 座位 / 研讨室 / 门禁的使用分析 —— `app/services/space_service.py`、
  `frontend/src/views/SpaceView.vue`、工具 `space_utilization`。
- 五份数据源：座位预约 49,466 · 研讨室预约 17,429 · 门禁刷卡 165,656 · 入馆人次 40,000 ·
  备考联盟登记 17,670。导入：`scripts/import_lib_data.py --dataset space`。
- **备考联盟文件有两张表，只能导一张。** 「预约登记」17,670 条是超集，Sheet1 的
  8,835 条（7,649 个学号）**全部**出现在前者里，只是多了「学期代码」列 ——
  两张都导会让总数变成 26,505，凭空多出 8,835 条重复记录。学期代码只用来补字段。
  该数据支持一条真实结论：63.5% 的备考学生登记过不止一次，他们要的是**按学期**
  固定的座位，而现有座位预约是 3 小时时段制 —— 这个缺口正是「备考专区」的依据。

**活动中心**

- 目录页 + 三种来源（手动 / 公众号批量导入 / 公众号 API 同步）——
  `app/services/activity_service.py`、`app/services/wechat/`、
  `frontend/src/views/ActivityCenterView.vue`、工具 `list_activities`。
- **抓取内容默认入草稿，且草稿绝不能泄露给学生。** 三条具体约束：
  1. 列表默认只返回 `published`；
  2. 单条读取对非管理员返回 **404 而不是 403**（403 会泄露资源存在）；
  3. `include_unpublished` 参数对非管理员**不生效** —— 查询参数不能成为绕过发布流程的入口；
  4. `list_activities` 工具也只返回已发布的活动，否则助手会把未核对的内容念出来。
     以上四条都有测试锁住（`tests/test_activities.py::TestDraftProtection`）。
- **`end_at` 为空不等于「永远进行中」。** 早先 `ongoing` 写成
  `end_at IS NULL OR end_at >= now`，于是 2020 年那条没有结束时间的活动在 2025 年
  同时出现在 `ongoing` 和 `past` 里。现在没有结束时间时按「当天结束」兜底，
  两个筛选**互补且不重叠**。
- **AI 整理在导入后于后台执行**（`activity_service.schedule_refinement` →
  `track_background_task`，与 PDF 导入管线同一套做法）。一条 8–20 秒，批量 20 条
  就是几分钟，同步等待必然超时。整理失败不回滚导入 —— 活动已入库、原文仍在。
- **一次 LLM 调用同时做「重排正文」与「抽取字段」。** 拆成两次在批量导入时翻倍计费
  （20 条链接 = 40 次调用），而模型读同一篇正文时本来就能同时做这两件事。
- **每个字段都必须给出原文依据，并回填校验。** `verify_evidence` 检查 AI 引用的
  `*_evidence` 片段是否**逐字出现在原文里**（做空白归一化，否则跨硬换行的**正确**依据
  会被误判）。这是绊线不是证明：它挡得住「编一个日期并顺手编一句依据」，
  挡不住「引用真实文字但理解错了」—— 后者只能靠人工核对。
- **依据不通过的字段要降级为草稿，但不清空值。** 清空会丢掉可能正确的信息；
  降级保证了它不会未经核对就展示给学生。`location` / `organizer` 曾经**通过了校验
  却没写回数据库**（`_REFINED_TEXT_FIELDS` 漏了这两个字段）—— 端到端验证脚本抓到的。
- **原文永不丢弃。** 首次整理时把当前 `content` 存进 `content_raw`，此后只覆盖
  `content`。AI 改写会出错，没有原文就无法复核。
- **正则交替必须长选项在前。** `主\s*办|主办单位|…` 会让「主办单位：历史学院」
  被 `主办` 先匹配掉，捕获组拿到 `单位：历史学院`。地点、主办两个模式都因此修过。
- **公众号 Provider 默认 `none` 而不是 `api`。** 没有凭据时选 `api` 只会得到一条
  必然失败的路径；`none` 会给出可操作提示（去配凭据，或用零凭据的批量粘贴）。
  未配置时同步接口返回 **503 + 提示**，不是 500。
  ⚠️ `api.py` 里的微信官方接口调用**从未对真实接口验证过**（本机无凭据）——
  首次启用前请按模块 docstring 里的清单逐条确认。

**最新消息（官网资讯 / 通知 / 讲座）**

- 独立于 `activities`：来源是 `zxzx`、`tzgg`、`jzxx` 三个图书馆官网栏目，数据存入 `latest_news`，同步运行状态存入 `latest_news_sync_runs`。
- `hourly_sync_loop` 在应用进程中启动，立即执行一次，之后每小时同步；管理员也可通过页面显式触发。同步有进程内互斥锁，项目维持单进程运行假设。
- 新消息先为 `pending`。AI 只负责判断是否适合公开，不改写事实；AI 响应无法解析、模型失败或正文抓取不足时继续待审。仅已发布记录可由公开 API 和 `search_latest_news` 返回。
- 对非管理员，未发布消息的单条详情表现为 404，`include_unpublished` 不生效。管理员可编辑字段、发布或撤下；撤下消息立即从 Agent 检索中消失。
- 抓取与管理员编辑的官网链接仅允许 `https://library.xujc.com/.../page.htm`，抓取不跟随重定向；Agent 引用必须保留原题名和官方原文链接。

**特藏数字人文（Tier 2.5）的界面约束**

- **图谱渲染用 Cytoscape，不再手写。** 手写 SVG + 力导向最终能跑，但代价是缩放/平移/
  命中检测/标签管理全要自己实现，而用户实际撞到的三个 bug 里**有两个源于这种自研状态管理**：
  聚焦 id 跨数据存活导致画布空白、模板引用已删除的变量导致整块不渲染。
  渲染引擎这类东西不该自己造。Cytoscape 是网络可视化事实标准（MIT、可离线）。
  **代价要说清楚**：`SpecialCollectionView` 分包从 28 KB 涨到约 452 KB。
- **布局参数必须按库的量纲来，不能从别处搬。** 我把手写布局的数值直接填进
  Cytoscape 的 cose，而两者的含义完全不同：

  | 参数              | 搬过来的值 | cose 默认 |
  | ----------------- | ---------- | --------- |
  | `nodeRepulsion`   | 12,000     | 400,000   |
  | `idealEdgeLength` | 100        | 10        |
  | `edgeElasticity`  | 0.35       | 100       |

  斥力小一个数量级、引力大一个数量级 → 30 个节点被吸成 107x107 一团，
  **每一对都重叠（435/435）**，靠 `fit` 放大 5.82 倍显示，
  于是节点画出来 212px、11px 的标签被放大成 63px。
  页面不会报任何错，只是难看且读不了。
- **Cytoscape 的布尔属性选择器必须用 `[!attr]`，不能用 `[attr = false]`。**
  `node[showLabel = false]` 是**非法**写法，而**不合法的选择器会匹配所有元素** ——
  于是 `label: ''` 作用到了每一个节点上，**整个图谱一个标签都不显示**。
  构建、615 个测试、浏览器控制台全都没有任何提示（Cytoscape 只往 stderr 写一行
  `The selector ... is invalid`，而且它的错误不走 `console.error`，走的是另一条通道）。
  正确写法是 `node[!showLabel]`（falsy）/ `node[?showLabel]`（truthy）。
  `scripts/verify_cytoscape_selectors.mjs` 从组件源码里读选择器逐条校验，
  并断言标签抑制规则**只命中该命中的那些** —— 语法合法不够，还要选中正确。
  它做过变异测试：把错误写法改回去，检查会失败。
- **`min-zoomed-font-size` 会静默吞掉全部标签。** 它是「缩放后小于这个像素就不画」。
  `fit` 之后 zoom 通常不到 1，于是 11px 的字号渲染出来低于阈值，**所有标签一起消失** ——
  概览图上一个标签没有、聚焦时只剩一个被放大到 63px 的标签，就是这么来的。
  现在设为 2（几乎不拦），字号改成按 zoom 反推的 13。
- **`fit()` 必须加上限。** 内容少不代表要撑满屏幕：实测 4 个节点时 fit 到 7.45x
  （标签 96.8px、节点 253px），聚焦单个枢纽时 2.76x（标签 35.9px）。
  现在统一走 `fitCapped()`（组件里的布局与工具栏按钮共用），上限 `MAX_FIT_ZOOM = 1.3`。
- **`circle` / `grid` 这类布局的半径要显式给。** 不给的话 Cytoscape 按视口推算，
  而 headless（或容器还没量到尺寸时）没有视口可用，会退化成 99x99 ——
  4 个节点全部重叠。`grid` 尤其糟，已被 `circle` + `avoidOverlap` 取代。
- **`scripts/verify_graph_render.mjs` 用真实参数跑 headless 布局。**
  参数从 `graphModel.js` **导入**而不是复制 —— 复制的话改了组件忘了改检查，
  检查会继续通过，那是在测副本。它断言渲染后的像素尺寸（重叠对数、标签 px、
  最大节点 px、fit 缩放），因为这四样任一出问题页面都不会报错。
  扫描参数用的临时脚本已经删掉；需要调参时按同样的方式临时写一个再删。
- **布局交给库，业务规则留在 `src/utils/graphModel.js`。** 那里只有纯数据变换 ——
  默认展示多少节点、聚焦时取谁的邻域、哪些节点配得上标签。它们与用哪个渲染库无关，
  所以既值得测也必须测（`scripts/verify_graph_model.mjs`，21 项断言）。
  **换库时务必删掉旧的布局代码**：留着的话验证脚本会继续全绿，但测的是一段没人调用的
  死代码 —— 比没有验证更糟，因为它看起来像覆盖。
- **`focusedId` 必须随数据失效。** 这是「聚焦某个作者后图谱空白」的根因：
  它指向具体节点 id 却不随数据更新，于是拿旧 id 过滤新数据得到 0 个节点，
  而「返回全图」会清掉它 —— 症状表现为「返回全部就正常」。
  判据是「这个 id 还在不在数据里」，不是「数据是否变了」：
  后者会在每次 props 引用变化时误清用户刚设的聚焦。
  `verify_graph_model.mjs` 里有这条的回归测试。
- **一个实体只能有一个节点，否则图谱会静默断成几块。**
  节点 id 是 `{kind}:{name}`，而同一个名字在不同三元组里可能带着**不同类型** ——
  「厦门大学嘉庚学院」作为主语时是 `concept`（默认值），作为「图书馆 所属机构为 …」
  的宾语时是 `org`。于是同一实体裂成两个节点，图谱变成两个互不相连的簇，
  用户的原话是「信息怎么这么离散」。
  现在 `load_graph` 先扫一遍为每个名字挑一个**最具体**的类型
  （person > org > work > event > place > time > concept）再建节点。
  **这是刻意的取舍**：真出现同名异指（既是地名又是人名）时会合并成一个，
  偶尔让两个实体挤在一起 —— 而不合并会**静默切断**图谱，代价大得多。
  名字本身就是这个图谱的身份（三元组存字符串，没有实体表）。
  `tests/test_graph_filters.py::TestEntityIdentity` 用「无同名节点」「单一连通分量」
  「具体类型优先」「id 格式不变」四条锁住，并做过变异测试。
- **空白画布必须说明原因。** 原来只留一个空容器，用户只能看到一片白，
  分不清「没有数据」「筛选太严」还是「聚焦失效」。现在三种情况各有对应文案。
- **学人档案走独立路由**（`/special/scholar/:id`，`ScholarProfileView.vue`）而不是抽展：
  论文列表、关系、同机构学人三块内容挤在窄栏里读不动，独立页面还能收藏与分享。
  非学人特藏内容量小，仍用抽展。
- **`content` 的解析在后端**（`special_collection_service.parse_papers`）。
  学人档案每行是一篇论文（`题名 | 期刊 | 年份`），解析规则是本项目自己的业务约定，
  要由 pytest 锁住 —— 前端只做展示与筛选，不重新解析，否则格式一变就有两处会错。
  解析刻意**宽容**：解析不出期刊或年份的行仍保留题名，因为丢一行等于凭空少一篇论文。
- **接口字段必须与 response_model 完全对齐。** `relations` 少一个 `id` 就抛
  `ResponseValidationError`（HTTP 500），而**单元测试与 schema 键检查都发现不了** ——
  只有带真实数据请求时才暴露。`test_scholar_profile.py` 里有这条的用例。
- **同一个数据库列在两个接口里叫两个名字。** `knowledge_triples.source_span` 在
  `GET /graph` 的边上叫 `evidence`，在 `GET /{id}/triples` 里叫 `source_span`。
  只读其中一个，总有一处会**静默不显示** —— 实测踩到过：详情抽展读 `evidence`
  拿到的一直是 undefined，于是「依据」那一行从来没出现过，而那 401,467 条关系
  是 **100% 有依据**的。前端都做了兼容（`evidenceOf()`），新增消费方也请两个都认。
- **npm 12 的 `allow-remote` 默认是 `none`。** 本仓库 `package-lock.json` 里
  114 个 `resolved` 指向 `registry.npmmirror.com`，与配置的 registry 不同源，
  于是 `npm install` 会被拒（`EALLOWREMOTE`）。装包要加 `--allow-remote=all`。
  另外 `node_modules` 曾比锁文件新（axios 1.20 vs 1.16、vue 3.5.43 vs 3.5.33），
  **任何 `npm install` 都会按锁文件把它们降级** —— CI 用的 `npm ci` 本来就是这套版本，
  所以是安全的，但心里要有数。
- **条目详情抽展**（`ItemDetailDrawer.vue`）：条目卡片原本是静态 `<article>`，
  没有任何点击入口，学者档案里最有价值的 `content`（全部论文列表）与抽取关系
  在界面上根本看不到。后端早就提供了 `GET /{id}` 与 `GET /{id}/triples`，只是没人调用。

**Tier 2**

- 特藏数字人文 —— `app/services/special_collection_service.py`（整理 / 知识图谱 / AI 策展）
- 多智能体演进 —— 按人格编译的多张图
- 馆藏管理智能体 —— `app/services/collection_insight_service.py`

**几条不可让步的设计约束**

- **特藏是独立的表 _和_ 独立的 Chroma collection**（`special_collections`），
  这样特藏检索不会被通用 FAQ 文本稀释。知识图谱三元组关系化存储并带 `source_span` 以便溯源；
  重新抽取是**替换**该条目的三元组，而不是追加。
- **`collection_insights` 是数据侧盘点。** 本项目没有 RFID/图像硬件，所以「自动盘点」
  指的是分析借阅与馆藏（采购缺口、闲置复本、编目重复、分类缺口）。
  阈值是 `collection_insight_service.py` 里的常量，并通过 `/api/v1/insights/thresholds`
  暴露以便复核结论。**破损检测确实需要硬件，本项目未实现 —— 不要宣称已实现。**
- **需求侧缺口归开放数据导入所有**（`category_gap` / `borrowed_hot`），
  `collection_insight_service` 只拥有 `purchase` / `idle` / `duplicate`。
  重算只替换自己拥有的类型。混淆两者曾把基于 36,908 条真实借阅的缺口，
  覆盖成基于 7 条种子借阅的荒谬结果（48512× —— 算术正确，毫无意义）。
- **空间结论只能是分布级。** 空间数据本身适合做「哪个区域/时段/院系」的分析，
  而这恰好绕开了开放数据读者标识不可信的坑（56,817 行只有 5,183 个唯一 ID）。
  `space_service` 只产出聚合结论，**绝不返回任何个人信息** —— 表里的
  `student_id` / `reader_id` 仅用于去重与计数。
- **峰值的判定必须相对于最忙的那个时段，不能用全天固定百分比。**
  这一条踩过真实的坑：原先用「单小时占全天 ≥12%」，而实测最高峰 18:00 的 19,380 次
  只占 11.70%，**没有任何小时达标，整条高峰洞察被静默丢弃** —— 页面看着正常，
  只是少了最重要的一条结论。固定百分比在不同客流分布下并不可靠。
- **知识图谱的边数上限是有意的，筛选才是功能。** 图谱有约 40 万条边，
  单次响应上限 1000（默认 300）—— 浏览器渲染不了更多，「全量显示」本身也不可读。
  因此 `load_graph` 的 `predicate` / `subject` 筛选**必须下推到 SQL**；
  在 Python 里过滤 40 万行会重演馆藏分析把数据库锁死的事故。
  统计接口的 `by_predicate` 前端筛选下拉框要用 —— 它曾经因为 `GraphStatsOut`
  没有该字段而被 Pydantic 静默丢弃，下拉框永远是空的。
- **后端有这个能力，不等于用户够得着。** 特藏的索引入口
  `POST /special-collections/reindex` **一直存在**，它的 docstring 里甚至写着
  「导入不会自动建立索引……知识库有 `reindex-all`，特藏没有」—— 但前端
  `specialCollection.js` 里**连一个 reindex 函数都没有**，视图里也没有按钮。
  `knowledge.js` 与 `regulations.js` 都有，唯独特藏漏了。
  后果：列表按 id 倒序（最新在前），所以新导入的条目排在第一页、整页显示「未索引」，
  而用户**没有任何办法改变它**。
  **这和 `evidence` / `source_span` 是同一类问题：能力在，但没有任何路径能到达它。**
  新增后端端点时，顺手确认前端真的有调用它的地方；反过来看到「某个状态永远不变」，
  先查是不是根本没人调用那个接口。
- **特藏的向量索引不会随导入自动建立。** 导入只写 SQLite 行；索引要靠
  `special_collection_service.reindex_items()`（`chunked=False`）。
  **不要用分块索引批量导入的学人记录**：它们的 `content` 是完整论文列表，
  分块后每位学者约 64 个向量（10,417 条 → 66 万），既慢到 ~1 条/秒，
  又会把向量库写坏 —— 一次 64 向量的 upsert 就让新集合的 metadata segment 与
  vector segment 失去同步，整个集合变成不可读。
  未分块 + 正文截断到 `BULK_EMBED_MAX_CONTENT`（2000 字符）后约 8 条/秒。
- **多模态在客户端。** 语音输入/播报用浏览器 Web Speech API
  （`frontend/src/composables/useSpeech.js`）：零密钥、音频不出本机。
  要特性检测（`asrSupported`/`ttsSupported`），不支持时隐藏入口。

---

## 5.5 演示数据（`scripts/seed_demo.py`）

项目有 29 张表，但**六张长期是空的**，对应三个功能根本没法演示：

| 空表                                 | 影响的功能           |
| ------------------------------------ | -------------------- |
| `community_groups` / `community_members` | 兴趣图谱与学习社群   |
| `exhibitions` / `exhibition_stops`   | AI 虚拟策展          |
| `reading_promotions`                 | 阅读推广             |
| `user_memory_entries`                | 助手长期记忆         |

另一处更明显：特藏表里 10,417 条**全是**一份英文文献库（海洋/环境学科 SCI 论文），
`minnan`（闽南地方文献）与 `language`（语言文化资料）**一条都没有** —— 而页面上就写着这两类。
「特藏全是英文」的观感就是这么来的。

```bash
cd backend
.venv/Scripts/python.exe scripts/fetch_demo_sources.py   # 联网抓取（只需跑一次）
.venv/Scripts/python.exe scripts/seed_demo.py             # 填充
.venv/Scripts/python.exe scripts/verify_demo_seed.py      # 完整循环验证
```

**抓取与播种分成两个脚本。** 抓取要联网、可能失败；播种只读
`data/demo_sources.json`，因此**离线可复现**，CI 里也能跑。

- **中文特藏来自 Wikidata（CC0，可再分发）**，不是编造的。
  `fetch_demo_sources.py` **不硬编码 QID** —— 手写 `wd:Q68744` 看着利落，
  但写错时 SPARQL 不报错、只返回空，于是你会得到一份空 fixture 而毫无察觉。
  它一律先用 `wbsearchentities` 按名称查，查不到就明确报错，并且**一个都没查到时不写文件**。
- **图谱里的关系也是真实的。** 「泉州市 —位于→ 福建省」取自 Wikidata 的 `P131`
  （就是「位于」本身），不是为了让图谱好看而编的。`test_demo_seed.py` 里有一条
  断言把这件事锁死：**每条三元组的 object 都必须能在 fixture 里找到出处**。
- **语料分两份：可再生的与人工整理的。**
  `data/demo_sources.json` 由 `fetch_demo_sources.py` 生成（Wikidata，CC0，可重跑）；
  `data/demo_curated.json` 是**人工整理、带引用、永不覆盖**的那份。
  混在一起的话，下次重跑抓取就把人工内容抹掉了 —— 和 manifest 被第二次运行覆盖成空列表
  是同一类问题。`test_demo_seed.py::TestCuratedCorpus` 里有一条断言把「两者不能同文件」锁住。
- **人工语料的每条 fact 都要有 `evidence`，且必须逐字出现在该条目正文里。**
  `validate_curated()` 在**写入数据库之前**自校验，不通过就整体中止（一行都不写）。
  这是自校验不是核验：它保证「引用」与「正文」两份数据彼此一致，挡得住抄写漏字，
  挡不住正文本身抄错 —— 后者只能靠人比对来源页面。写这份语料时就有一条 fact
  的依据放错了条目，是这条检查抓出来的。
- **`source_url` 用标记，真实出处写进正文。** 人工条目的 `source_url` 是
  `demo:curated:<key>`（`--reset` 与同步逻辑靠前缀认人，保证可重复运行），
  而真实来源链接与访问日期写在正文末尾（用于溯源）。两者都要，缺一不可。
- **自动展开要排除已显式列出的实体。** `fetch_demo_sources.py` 的 `related_places`
  是从闽南三市展开的下级地点，其中必然包含手工放进 `institutions` 的厦门大学、集美学村。
  同一个 qid 出现在两组会生成两条 `source_url` 相同的行，写库时后写的覆盖先写的。
  `test_qids_are_unique` 把这条锁住 —— 它就是这样发现的。
- **只收中文标题的条目。** fixture 里 10/75 是英文（`Xiamen Shimao Cross-Strait Plaza
  Tower B` 这类商业建筑），放进中文馆的地方文献特藏就是噪音。
- **播种是同步语义，不只是 upsert。** 产物里没有的 demo 行会被删掉 ——
  只做 upsert 的话，每次调整语料都会把上一轮造出来、这一轮不再产出的行留在库里
  （实测加「只收中文」过滤后就漏下了 10 条英文条目）。
- **`--reset` 按标记删除，不靠 manifest。** 实测踩到过：`reading_promotions`
  在 reset 后残留 3 条 —— 第二次运行时没有新建，manifest 里的 `promotion_ids`
  被覆盖成了空列表。manifest 是会漂移的状态，写进行里的标记才是自带的信息。
- **删除顺序不能随意。** 只要还有一行通过外键指向用户，删除就会被 SQLite 拒绝
  （`FOREIGN KEY constraint failed`）。依赖表要全部先清掉：推荐记录、偏好标签、
  记忆、借阅、社群成员，然后是消息再是会话（外键链），最后才是用户。
  **清理脚本自己坏掉比没有清理脚本更危险**，因为用户以为已经清干净了。
- **`verify_demo_seed.py` 不是装饰。** 这个脚本出错的方式几乎都是静默的，
  而**没有一种会被单元测试发现**（单元测试不碰数据库）：

  | 出错方式                     | 症状                                   |
  | ---------------------------- | -------------------------------------- |
  | 不幂等                       | 社群成员 160 -> 224                    |
  | 重置漏表                     | `reading_promotions` 残留 3 条         |
  | 外键顺序错                   | `FOREIGN KEY constraint failed`        |
  | 字段名错                     | 只在「一个 demo 用户都没有」时抛异常   |

  所以它真的跑一遍完整循环并在每一步断言，最后比对真实数据（学人档案 / 三元组 / 馆藏）
  是否分毫未动。它会临时改动数据库，结束时恢复成「已填充」状态。
- **单元测试只测纯函数**（fixture -> 行数据的转换）。真的去跑播种脚本会改开发者的库，
  那是集成验证该做的事，不该混进 `pytest`。

## 6. 开放数据导入（`lib-data/`）

大赛提供 9 份数据集（约 410 万行），由 `backend/scripts/import_lib_data.py` 导入：
`--dataset scholars | books | borrowings | space | all`。

**当前已导入**：10,417 条学人档案 + 约 40 万条三元组、453,233 册馆藏目录、馆藏洞察与
7 条空间洞察（含备考联盟）。
（三元组总数会随重跑变化 —— 导入对每个学者是**替换**语义，不是累加。文档里不要写死这个数字。）
`library.db` ≈ **395 MB**（这是导入馆藏后的完整体积；只导入学者库时约 194 MB）。

- **`lib-data/` 已 gitignore**（约 107 MB 真实读者行为记录）。不要提交。
- **读者标识是匿名化占位值，不是真实主键。** 读者数据 56,817 行只有 **5,183 个唯一 ID**
  （复用 11×），其中 **78.1%** 对应多个院系。所以**个性化、兴趣图谱、生命周期
  无法用这份数据验证**，必须继续用真实登录用户。
  书、空间、时间、论文这四个维度是真实可用的。
- **只有学者库（39,861 篇论文）是完全真实的**，也是特藏的数据来源。
- **导入是幂等的**（`source_url = "libdata:scholar:<规范化姓名>"`），重复运行是更新而非重复插入。
  实测第二次运行报 `created: 10,117, updated: 300`。
- **这些三元组不调用 LLM。** 学者库的关系本来就是列（作者/单位/期刊/日期），
  由 `lib_data_service.build_triples()` 确定性生成，`confidence="high"` 且带精确 `source_span`。
  LLM 抽取留给**非结构化**文本（公众号文章、PDF 正文）。
- **两个解析陷阱**（均已由 `tests/test_lib_data.py` 锁住）：
  1. `作者单位` 里机构在 `[...]` **之后** —— 方括号内是**作者名**。
     按括号内解析会得到「高频机构 = 人名」。
  2. `论文分类` 是**文献类型**（Article / Review / …共 34 种），不是学科分类。
     该表没有学科字段，不要把它当学科写入。
- **`graph_stats.top_subjects` 必须过滤 `subject_type == "person"`。**
  `subject` 同时装论文题名，而 GBD（全球疾病负担）那类论文有约 900 位共同作者，
  否则会完全淹没榜单。
- 一次完整导入约 3 分钟。用 `--min-papers`（默认 5）调节规模。

### 空间类数据集的两个陷阱

1. **`max_row` 不等于数据行数。** 入馆人次表的 openpyxl `max_row` 是 56,818
   （看起来正好覆盖全部读者），但**第 40,002 行之后全是空的**，真实数据只有 40,000 行。
   门禁刷卡同理（168,069 vs 165,656）。判断行数必须数非空行，不能信 `max_row`。
2. **原始文件按数据集类别分目录存放**（`lib-data/座位系统数据/座位预约.csv`）。
   另外：PowerShell 的 `Get-ChildItem -File` 在这里会把**目录**误报成 1 字节文件，
   据此判断「数据丢了」是错的 —— 用 `-Recurse` 或 Python 的 `iterdir()` 复核。

---

## 7. 技术陷阱

### 7.1 数据库与 ORM

- SQLite 外键由 `app/database/session.py` 的 connect 监听器逐连接开启。
  所有 `relationship()` 都用显式 `back_populates`（SQLAlchemy 2.0 风格）。
- **给已有表加列必须走 `_run_migrations`，`create_all` 不会加列。**
  `Base.metadata.create_all` 只创建缺失的**表**；表已存在时它什么都不做，即使模型里
  多了新列。给 `activities` 加 AI 整理字段时踩到过：模型加了列、`create_all` 不报错、
  第一次 INSERT 才炸在 `table activities has no column named content_raw`。
  任何**向已有表**加列都要在 `_run_migrations` 里补一段 `ALTER TABLE ... ADD COLUMN`
  （并配 `CREATE INDEX IF NOT EXISTS`），否则所有存量数据库都会在首次写入时失败。
- **`app/database/session.py` 里的五条 PRAGMA 一条都不能删：**

  | PRAGMA               | 作用                                                                                                                                                         |
  | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
  | `foreign_keys=ON`    | SQLite 默认不强制外键                                                                                                                                        |
  | `temp_store=MEMORY`  | 缺了它，大表 `GROUP BY`/`ORDER BY` 或大批量插入事务会报 `unable to open database file`（本环境禁用系统临时目录；错误信息指向数据库文件，真实原因在临时存储） |
  | `journal_mode=WAL`   | **默认 rollback-journal 模式下，一个写者会阻塞所有读者**                                                                                                     |
  | `busy_timeout=15000` | 等锁 15 秒而非默认 5 秒                                                                                                                                      |
  | `synchronous=NORMAL` | WAL 的推荐搭配                                                                                                                                               |

  用原生 `sqlite3` 写临时脚本时必须自己设 `PRAGMA temp_store=MEMORY`；
  走 SQLAlchemy 的会自动带上。

- **向量操作走服务层，不要直接碰 ChromaDB。** 两个入口用途不同，别混：
  - `RAGService.replace_entry_vectors()` —— **重新索引**用。它**先算嵌入再删旧向量**，
    所以嵌入失败不会把已索引内容从检索中抹掉。旧实现「先删后嵌 + 吞异常」
    会返回 200 且 `is_vectorized=True`，实际向量为 0。
  - `RAGService.delete_entry_vectors()` —— **条目被删除时**清掉它的向量。
- **`BOOK_DATA_SOURCE` 切换图书数据源**：`db`（默认，本地 SQLite）或 `online`（真实 OPAC）。
  图书工具统一经 `app/tools/common.py` 分发，不要在各工具里各写一套分支。
- **`Book.marc_no`（唯一）/ `Book.call_no`（索引）在 `db` 与 `online` 两种模式下都有效。**
  它们由开放数据导入填充（453,233 / 453,138 行）。这一点曾经不成立：
  工具在 db 模式下忽略这两个参数、退回模糊书名匹配，
  而 docstring 和提示词还告诉模型它们只在线可用。
  `common.identifier_conditions()` 是构建精确匹配条件的**唯一**位置；
  `get_book_location` 先试编号，未命中才回退书名并说明。
- **架位回退为索书号。** 导入的馆藏书目没有 `Location` 行，但中文图书馆**按索书号排架**，
  所以索书号就是架位。`format_location(location, call_no)` 此时返回
  `按索书号 I247.5/628.99 排架`。没有这个回退时，45 万册导入馆藏全部显示「位置未录入」，
  `get_book_location` 对整个真实馆藏形同虚设。22 册种子示例书保留其 `Location` 渲染。

### 7.2 模型与下载

- **`HF_HOME` 必须在 `app/config.py` 里设置，不能更晚。**
  `huggingface_hub` 在**自身 import 时**读取 `HF_HOME` 并固化为 `constants.HF_HUB_CACHE`，
  之后再设环境变量**完全无效**。它曾经设在 `reranker_service` 里，但
  `import app.main` 的模块级导入链会先把 `huggingface_hub` 拉进来，
  而 `reranker_service` 是 lifespan 里才导入的 —— 于是缓存冻结到
  `~/.cache/huggingface`，重排报 `WinError 5: Access is denied`，
  RAG **静默降级**为按向量分数排序。`config.py` 是任何东西最先导入的模块，是唯一安全位置。
  **回归检查**：在**干净进程**中 `import app.main`，断言
  `constants.HF_HUB_CACHE == os.path.join(HF_HOME, "hub")`。
  另注意 Windows 上 `os.access(dir, os.W_OK)` 对坏目录会返回 `True`，
  而实际写入抛 `PermissionError` —— **不要信 `os.access`**。
- **重排在后台加载 + 有界等待。** `RerankerService.warm_up_async()` 在后台线程加载，
  调用方用有界的 `_ready.wait(timeout)`，加载失败进入冷却期，
  所以一个卡住的 HuggingFace 下载**不会**永久阻塞所有检索，只是降级排序。
  `load_blocking()` 是同步变体。
- **DeepSeek 思考模式**默认关闭（`DEEPSEEK_THINKING=disabled`）。
  DeepSeek 默认开启思考，而带 `tools` 的请求要求每轮都回传 `reasoning_content`，
  否则返回 **HTTP 400**；思考开启时 `temperature` 被忽略。
  `agent_service._extract_text()` 从流式分块中**丢弃** reasoning 块
  （只取 `type in (None, "text")`），它本身不做回传 —— 开启 thinking 时的正确性
  依赖 `langchain-deepseek` 内部处理。**除非已验证工具调用轮次返回 200，否则保持默认。**
- **模型名用 `deepseek-flash`**，`deepseek-v4-flash` 是已退役别名。
- **ChromaDB 是同步 API。** `init_chromadb()` 以及任何触碰 `RAGService` 的调用
  必须经 `asyncio.to_thread()`。客户端关闭由 `_client_lock` 保护。
- **流式安全**：`asyncio.timeout(120)` 包住 `astream_events`，避免 Provider 挂起长期占用请求。
- **阻塞操作**：bcrypt 哈希/校验在登录与管理端密码路径上通过 `asyncio.to_thread` 下放 —— 保持这样。

### 7.3 前端

- **SSE 手动解析**：用原生 `fetch` + 行缓冲，不用 `EventSource`；每条消息一个 `AbortController`。
  帧以**空行**分隔，`event:` 只在自身帧内有效 —— 曾因为把 `event` 留在读取循环里，
  分块边界切开 `event:`/`data:` 对时整帧丢失。
- **CSS 变量一律带 `--color-` / `--space-` / `--radius-` 前缀，且写错了不会报错。**
  真实 token 定义在 `frontend/src/style.css`。**构建和 lint 都不会捕获未定义的
  CSS 变量** —— 它只是静默解析为空值，面板变成无色。新增样式后必须把
  `var(--x)` 逐个对照 `style.css` 验证（本轮 SpaceView 就全部写错了一遍）。
  同理 `AppIcon.vue` 是纯 `v-if` 链且**没有兜底分支**：图标名不存在就什么都不渲染，
  可用名共 27 个（grep "resolved === " 可列全），新增前先确认。
- **Vue/Prettier 陷阱**：多语句内联处理器（`@click="a = 1; b()"`）会被 Prettier
  拆成多行并丢掉分隔符，产生非法 JS。**处理器里永远只写单个方法调用。**
- **RAG 引用（`sources` 事件）**：`search_knowledge_base` 把引用元数据发布到
  `app/utils/context.py` 里请求级的 `SourcesCollector` ——
  工具只能向模型返回字符串，没有别的通道把结构化引用交回 HTTP 处理器。
  chat 路由在流结束、`done` **之前**发出 SSE `sources` 帧，
  因为前端在 `onDone` 里把引用附加到它构建的助手消息上。
  引用同时写入 `ChatMessage.sources`，`MessageResponse.sources` 让历史消息无需重放 SSE 也能展示。
  **失败路径也必须发 `sources`** —— 早期版本只在流正常结束时发，导致「检索成功但回答失败」时引用被丢弃。
  为什么跨任务可见：ContextVar 在子任务中是**拷贝**，但拷贝共享同一对象引用，
  所以在 Agent 任务内修改这个**可变对象**对创建它的处理器可见
  （重新赋值 ContextVar 本身则不会回传）。

### 7.4 本机环境

- **绝不用 PowerShell 往返 UTF-8 文件。** 控制台代码页是 GBK，
  `Get-Content -Raw` 会把中文按 GBK 读进来、再按 UTF-8 写回，产生乱码。
  用编辑/写入工具或 Python 脚本。
- **PowerShell 会吃掉内联 Python 里的反引号**（反引号是它的转义符）。
  需要写含反引号或复杂引号的脚本时，先落盘成 `.py` 文件再执行。

### 7.5 其它

- **抓取外部链接的 SSRF 防护是分层的，三层都不能删**（`DocumentService.scrape_wechat_url`）：
  1. `validate_wechat_url` —— 协议白名单（挡 `file:`/`ftp:`）+ 字面 IP 黑名单 +
     主机名黑名单（`localhost`、`.local`、`.internal`）；
  2. **DNS 解析后再查一次**（`socket.getaddrinfo`），任一结果非 `is_global` 就拒绝 ——
     这一层挡的是 **DNS rebinding**：域名第一次解析到公网、请求时解析到内网；
  3. `follow_redirects=False` + 显式拒绝 3xx + `trust_env=False` ——
     重定向与代理环境变量都能**绕过前两层的地址检查**。
     活动中心的「批量导入链接」和特藏的「从公众号导入」都走这条管线，所以这三层同时护着两处。
- **测 SSRF 要用带 `Location` 的重定向。** `tests/test_wechat_import.py` 里原本有一个
  「不跟随重定向」的用例，但它返回的是**没有 `Location` 的 302** —— httpx 无法跟随一个
  没有目标的重定向，于是 `follow_redirects` 设成 `True` 或 `False` 结果完全一样，
  真正拦住它的是后面的状态码判断。**那个用例无论设置在不在都会通过**，
  把设置改成 `True` 后 `http://169.254.169.254/` 会被真实请求到，而它抓不到。
  现在补了 `test_redirect_with_a_target_is_not_followed`，并用
  「内网地址一次都没被请求过」作为断言 —— 只看是否抛异常会漏掉
  「先跟随、再因为别的原因报错」。
  **教训：一个永远通过的测试比没有测试更糟**，它让人以为那道防线是有人守的。
- **配置**：`app/config.py` 用 `os.getenv()` 读取，并通过 `python-dotenv`
  自动加载 `backend/.env`（不是项目根目录）。`SECRET_KEY` 未设置时自动生成并持久化到
  `data/.secret_key`；生产环境请显式设置。**已知泄漏的密钥会被拒绝启动。**
- **联网搜索**是可插拔 Provider（`app/services/search/`），由 `SEARCH_PROVIDER` 选择
  （默认 `bocha`，另有 `baidu`、`searxng`、`none`），**不需要容器**。
  未配置凭据时降级为提示文本，绝不抛异常。
- **并发**：`CheckpointService.get_saver()` 与 `AgentService.initialize()` 用类级
  `asyncio.Lock()` 做双重检查加锁。在 import 时构造锁在 Python 3.10+ 上是安全的
  （asyncio 原语首次使用才绑定事件循环），**不要给它加懒初始化守卫**。
- **lint/format**：`ruff check` 与 `ruff format --check` 必须都通过。
  `pyproject.toml` 设了 `lines-after-imports = 2`；设成 `1` 会让 linter 和 formatter
  在每个「import 后紧跟 class」的文件上互相打架。

---

## 8. 文档数字一致性检查

文档里的计数（工具数 / 端点数 / 表数 / 测试数 / 页面数 / API 模块数）**漂移过很多次**：
加一个端点或测试模块，README 里的数字就悄悄错了，而所有测试仍然全绿。
人工同步靠不住，所以有了 `backend/scripts/check_docs.py`：

```bash
cd backend
.venv/Scripts/python.exe scripts/check_docs.py             # 只报告（CI 用，不一致则退出码 1）
.venv/Scripts/python.exe scripts/check_docs.py --fix       # 直接改文档里的数字
.venv/Scripts/python.exe scripts/check_docs.py --selftest  # 验证每个指标都真的有正则命中
```

**改完数字一定要跑一次 `--fix` 再跑测试**，不要手工搜替换 —— 同一个数字在不同文档里
有四五种写法（`# 615 个离线测试` / `615 个测试，全部离线` / `615 项自动化测试通过` /
`（24 个模块）`），手工必漏。

`--selftest` 不是装饰：一个「没有正则命中、于是永远通过」的检查比没有检查更糟。
这个脚本自己就犯过一次 —— 守卫条件写成了 `if 'test_files' in text`，
条件为真但替换因前缀不符而空转（ruff 会去掉冗余的 `f` 前缀），
于是打印「已补」却什么都没改，测试数因此少同步了一轮。

---

## 9. 提交前检查清单

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q              # 必须全绿
.venv/Scripts/python.exe -m ruff check             # 必须无输出
.venv/Scripts/python.exe -m ruff format --check    # 必须无输出

cd ../frontend
npm run build                                      # 必须构建通过
```

另外自查：

- [ ] 新增/删除了工具？三处都同步了（`registry.py`、`TOOL_GUIDANCE`、`TOOL_META`）。
- [ ] 新增了在整表上迭代的查询？已在 45 万行规模上验证，或已下推到 SQL。
- [ ] 改了 `session.py` 的 PRAGMA？确认没有删掉任何一条。
- [ ] 改了文档里的任何数字？跑 `scripts/check_docs.py --fix`，不要手工搜替换。
- [ ] 改了行为却只更新了代码注释？同步更新 `AGENTS.md`（本文件是事实源）
      与对应的 `README` / `TEST_PLAN`。

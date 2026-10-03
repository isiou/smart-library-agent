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

> 测试数量**故意不写死在这里** —— 它在本次开发中漂移过 7 次，每次都有人忘记同步。
> 需要准确数字时看实际输出。

---

## 2. 架构与入口

- **后端**：FastAPI → 服务层 → LangGraph ReAct Agent（`langchain.agents.create_agent`）
  → 对话模型 + **13 个工具** + ChromaDB RAG。
- **对话 Provider**（`LLM_PROVIDER`）：`deepseek`（默认，在线 API，需 `DEEPSEEK_API_KEY`）
  或 `ollama`（本地离线开发）。构建于 `app/services/llm_factory.py`。
- **前端**：Vue 3 SPA + Pinia + Vue Router。对话页用原生 `fetch` + `ReadableStream`
  处理 SSE；其余页面用 Axios。
- **存储**：SQLite（业务数据，**25 张表**）+ ChromaDB（向量）。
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
- 四份数据源：座位预约 49,466 · 研讨室预约 17,429 · 门禁刷卡 165,656 · 入馆人次 40,000。
  导入：`scripts/import_lib_data.py --dataset space`。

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

## 6. 开放数据导入（`lib-data/`）

大赛提供 9 份数据集（约 410 万行），由 `backend/scripts/import_lib_data.py` 导入：
`--dataset scholars | books | borrowings | space | all`。

**当前已导入**：10,417 条学人档案 + 约 40 万条三元组、453,233 册馆藏目录、6 条馆藏洞察。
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
  可用名共 20 个，新增前先确认。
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

## 8. 提交前检查清单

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
- [ ] 改了文档里的任何数字（工具数、端点数、表数、测试数）？全仓库搜索同步，
      别只改一个文件 —— 这类数字漏改过 7 次。
- [ ] 改了行为却只更新了代码注释？同步更新 `AGENTS.md`（本文件是事实源）
      与对应的 `README` / `TEST_PLAN`。

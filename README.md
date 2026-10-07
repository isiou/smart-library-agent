# AI 图书馆智能系统

基于大模型与 RAG 的智能图书馆助手：图书检索、规章查询、个性化推荐、长期记忆、联网补充，
并面向「设计 2030 年的图书馆」扩展了虚拟馆员人格、全生命周期服务、特藏数字人文与馆藏智能体。

对话默认接入 **DeepSeek 在线 API**，可切换为本地 Ollama 离线运行；向量化与重排始终用本地模型以控制成本。

---

## 技术栈

| 层       | 技术                                                                 |
| -------- | -------------------------------------------------------------------- |
| 对话模型 | `deepseek-flash`（DeepSeek API，默认）／`qwen3.5:4b`（Ollama，可选） |
| LLM 编排 | LangChain + LangGraph（ReAct Agent，**15 个工具**）                  |
| 向量化   | `bge-m3`（Ollama 本地嵌入）                                          |
| 重排序   | `bge-reranker-v2-m3`（本地 CrossEncoder）                            |
| 向量库   | ChromaDB（嵌入式持久化，**5 个 collection**）                        |
| 业务库   | SQLite + SQLAlchemy async（**29 张表**，仅支持 SQLite）              |
| 后端框架 | FastAPI + Uvicorn（Python 3.12+）                                    |
| 认证     | JWT (HS256) + bcrypt                                                 |
| 联网搜索 | 可插拔 Provider：博查／百度千帆／SearXNG（均无需容器）               |
| 前端框架 | Vue 3 + Vite + Pinia + Vue Router（**15 个页面**）                   |

---

## 快速启动

### 一键启动（推荐）

```bash
python start.py
```

一条命令做完这些事，**已经就绪的步骤会自动跳过**：

1. 检查环境（Python 3.12+ / Node 20.19+ / npm / Ollama）
2. 装依赖（建 `backend/.venv`、`pip install`、`npm ci`）
3. 建演示数据（示例馆藏 / 虚拟用户 / 中文特藏 / 社群 / 展线 / 推广 / 活动）
4. 拉 Ollama 模型并**建立向量索引**
5. 起后端与前端，打印访问地址与演示账号

```bash
python start.py --full        # 数据用完整档：另加约 410 万行真实开放数据（需 lib-data/）
python start.py --reset       # 强制重建演示数据（幂等，不会碰真实数据）
python start.py --no-install  # 跳过依赖检查（已装好的机器上更快）
python start.py --backend-only
```

> **第 4 步里的「建立向量索引」是最容易漏的一步。** 导入只写 SQLite 行，
> 索引不会自动建立 —— 忘了它，语义检索一条都搜不到，而且**没有任何报错**。
> `start.py` 把它和其余步骤一起做掉。

只想要数据、不起服务：

```bash
cd backend
.venv/Scripts/python.exe scripts/init_demo.py            # 轻量档，约 1-2 分钟
.venv/Scripts/python.exe scripts/init_demo.py --full     # 含真实开放数据，约 3-5 分钟
```

`init_demo.py` 结束时**逐项核对每个功能是否真的有数据**（615 项），
而不是只报告「脚本跑完了」——「说成功」和「页面上有东西」是两件事。

### 手动分步

```bash
# 1. 后端依赖（虚拟环境位于 backend/.venv，不在项目根目录）
cd backend
python -m venv .venv                                              # 如尚未创建
.venv/Scripts/python.exe -m pip install -r requirements.txt      # Windows
# .venv/bin/pip install -r requirements.txt                      # Linux/macOS

# 2. 配置 DeepSeek API Key（对话与文档精炼的默认 Provider）
#    在 backend/.env 中写入：DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx
#    获取地址：https://platform.deepseek.com/
#    没有 Key？设 LLM_PROVIDER=ollama 即可用本地模型离线运行。

# 3. 灌入示例数据（无需 Ollama 也能跑通；向量化失败会告警并跳过）
.venv/Scripts/python.exe seed_data.py

# 把每个功能都填满演示数据（中文特藏 / 社群 / 策展 / 推广 / 记忆 / 活动）
.venv/Scripts/python.exe scripts/seed_demo.py

# 4. 启动后端 (http://127.0.0.1:8000, Swagger: /docs)
.venv/Scripts/python.exe run.py
```

```bash
# 5. 启动前端 (http://localhost:5173)
cd frontend
npm ci && npm run dev
```

> **务必用 `.venv/Scripts/python.exe` 启动，不要用 `py` 或裸 `python`。**
> 两者可能解析到系统解释器，而 `.venv` 的 `pyvenv.cfg` 是
> `include-system-site-packages = false`，会直接 `ModuleNotFoundError`。

**测试账号**：

| 账号       | 密码     | 角色   | 说明                          |
| ---------- | -------- | ------ | ----------------------------- |
| `admin`    | `123456` | 管理员 | 完整权限                      |
| `student1` | `123456` | 学生   | 张三，软件工程，偏好科幻/编程 |
| `student2` | `123456` | 学生   | 李四，大一，中国古代文学      |

> `seed_data.py` 只在数据库为空时插入数据。重复运行会提示「已有 N 本图书，跳过」。

**可选：导入图书馆开放数据**（真实馆藏 / 学者库 / 借阅需求，约 107 MB，见
[开放数据导入](#开放数据导入)）：

```bash
cd backend
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset all
```

---

## 功能

### 智能对话（核心）

- 自然语言图书检索、规章查询、借阅咨询、个性化荐书。
- **15 个工具**：时间查询、图书搜索、图书详情、位置查询、馆内推荐、知识库与规章检索
  （单工具 `scope` 参数同时覆盖两类数据）、联网搜索、偏好记忆、推荐反馈、最新消息检索、
  **阅读推广生成**、**特藏检索**、**馆藏分析**。
- **SSE 流式通信**：前端用原生 `fetch` + `AbortController`，支持精确中断；帧按空行分隔解析。
- **提问时的三个开关**（输入框内，与设置项分开）：
  **深度思考**（本轮启用模型推理，更慢更贵；已在带工具调用的轮次验证可用）、
  **联网搜索**（本轮允许模型联网补充馆藏与规章之外的信息，并要求标注来源）、
  **附件**（上传 PDF / Word / 文本，服务端抽取正文后就文件内容提问，仅对当次消息有效）。
- **思考过程可见**：开着深度思考时，回答上方是一条**过程时间线** ——
  思考与工具调用按发生顺序交错排列（先想了什么 → 查了什么 → 又想了什么 → 再查什么），
  进行中是「正在思考…」/「正在检索资料…」，回答开始后自动收起为
  「已思考（用时 N 秒）」，可随时手动展开回看。思考内容与耗时随消息落库，刷新后仍能查看。
- **引用溯源**：RAG 命中时推送 `sources` 事件，回答下方展示「参考 N 条来源」面板
  （条目名、分类、来源、相关度），随消息落库，刷新后仍可见。
- **会话标题由模型生成**：首轮结束时根据用户的第一句话概括出不超过 16 字的标题并入库，
  而不是截取第一句话的前 50 个字符 —— 后者会让侧栏里全是「帮我找几本关于闽南文化的书，最……」。
  生成与回答**并发**执行，因此不抬高首字延迟；模型不可用时退回首句截断，标题永不为空。
- **长期记忆**：跨会话持久化用户画像、偏好标签（带权重）、借阅历史；记忆工具**在工具内部直接落库**。
  独立的 `/memory` 页面可查看全部记忆，并支持两个操作：**按借阅记录重新生成**偏好标签
  （只替换「由借阅派生」的那一类，不碰你在对话里表达的偏好与推荐反馈），以及**清空全部记忆**。
- **游客模式**：未登录可浏览图书、规章、特藏并体验对话（**不持久化**，回合结束即清理 checkpoint；
  游客会话不落库，因此没有标题）。

#### 虚拟馆员人格

三套人格（**厦小嘉** 全能参考咨询 / **嘉小书** 阅读陪伴 / **南扬** 学术支持），
各自声明服务场景与多模态能力。人格属于 **system prompt**：每个人格编译一张独立的
LangGraph 图，共享模型、工具、checkpointer 与 store。

多模态用浏览器 **Web Speech API**（语音输入 / 朗读），零密钥、音频不出本机；
不支持的浏览器会自动隐藏入口。

#### 全生命周期读者服务

按 `User.grade` 推导 8 个服务阶段（新生 / 大二 / 大三 / 大四 / 研究生 / 教师 / 校友 / 通用），
每轮对话注入该阶段的服务重点。年级同时接受**入学年份**（`2024`、`2024级`、`24`）与**标签**（`大三`、`研一`、`校友`）。

### 个性化推荐

- 结合院系/专业/借阅记录/偏好标签生成个性化推荐关键词。
- 完整链路：推荐 → 兴趣 → 详情展开 → 反馈记录。
- **反馈匹配**：反馈会匹配该用户最近 20 条 `RecommendationRecord`，精准更新偏好权重。

### 兴趣图谱与学习社群

用**偏好标签 + 借阅类目 + 历史检索词**经 `bge-m3` 向量化后做余弦相似度，
产出学习伙伴撮合与可解释的社群聚类（每个社群锚定一个可命名的主题，成员按到主题质心的相似度决定）。
附带读者—兴趣二分图可视化。嵌入不可用时自动退化为标签重叠度，并在响应中标注。

### 特藏数字人文

围绕闽南地方文献 / 红树学人档案 / 语言文化资料：

- **独立表 + 独立 Chroma collection**，避免通用 FAQ 稀释特藏检索。
- **语义检索** + 结构化检索两条路径。
- **知识图谱**：`(主体, 关系, 客体)` 三元组，每条带 `source_span` 原文依据；重新抽取是**替换**而非追加。
  图谱约 40 万条边，而单次响应上限 1000 —— 因此提供三档筛选：**按关系类型**、
  **聚焦某个学者/机构的自我网络**、**每页边数**。没有筛选这张图无法渲染。
- **AI 虚拟策展**：只能引用藏品清单内的 `item_id`，虚构条目会被丢弃。
- 管理员在特藏页的「资源管理」中可新增、编辑、删除条目并重新抽取关系；编辑来源正文时旧关系会清除，避免图谱继续展示过期依据。

### AI 辅导与馆藏管理

- **图书馆辅导问答**：以 `scope` 单工具同时覆盖知识库与规章制度。
- **馆藏分析**（管理员）：「馆藏分析」页面读取快照，展示采购建议、闲置盘点、编目重复与分类缺口，
  每条洞察带 `evidence` 数据依据与判定阈值，便于复核。需求侧缺口来自开放数据导入（见下）。

### 空间使用分析

围绕大赛「空间」维度，用图书馆开放数据的四份空间类数据集回答**分布级**问题：

- **入馆高峰**：分时人流（165,656 次刷卡，18 个小时），识别高峰与低谷时段并给出排班建议。
- **座位区域分布**：区域 / 楼层 / 时段 / 状态四维统计（49,466 条预约），
  识别冷热区、超时签退率（5.8%）与预约未到率（4.5%）。
- **研讨室利用**：8 间房间的预约量与平均到组人数（17,429 条预约），标记低效房间。
- **到馆频次结构**：40,000 名读者的累计到馆分布（人均 94.8 次 vs 中位数 24 次），
  揭示使用集中在少数重度读者身上。

> **数据边界**：这是**历史快照**（座位 2022 年、研讨室 2018 年起、门禁 2024 年），
> **不是实时空位**。读者标识是匿名占位值，因此所有结论都是楼层/区域/时段/院系级的分布，
> 页面与工具都会明确说明这两点。

### AI 解读层（空间解读 / 个人阅读画像）

**事实由确定性计算产出，AI 只写解读。** 数字永远来自 SQL 聚合，大模型不生成任何数字，
只把已经算准的数据讲成人话 —— 所以幻觉没有藏身之处。

- **空间解读**（管理员）：把 18 组聚合事实交给模型，产出针对本馆数据的分析与建议。
- **个人阅读画像**（读者本人）：只用该用户自己的借阅、偏好与推荐反馈。
  开放数据里的读者标识是匿名占位值、与账号无法关联，因此画像**不含**到馆/座位/研讨室数据，
  这一点随结果一起返回，不会被误读。

三条工程约束：

1. **按钮触发，绝不自动调用** —— 一次 3–10 秒且真实计费。所以生成走 `POST`，读取走 `GET`；
2. **结果落库缓存**，键是 `(scope, subject_key)`，`fingerprint` 为输入事实的哈希 ——
   数据一变指纹就变，旧解读自动失效，不会拿过期结论糊弄人；
3. **回填校验**：输出里出现、但输入事实中没有的数字会被列出来提示。
   它是绊线而非证明 —— 无法区分「模型正确推算的百分比」与「编造」，
   所以事实构建器会预先把常见百分比算好，让这个列表保持信号。

> 空间解读页里 **AI 解读置顶**，确定性洞察与判定阈值在下方作为它的数据依据：
> 两者是观点与事实的关系，不能互相替代。

### 活动中心（学生可读、管理员可改）

三种来源写同一张表，所以页面上的展示、筛选、排序完全一致：

| 来源            | 说明                                                               | 需要凭据 |
| --------------- | ------------------------------------------------------------------ | -------- |
| `manual`        | 管理员在页面上手动录入或编辑                                       | 否       |
| `wechat_import` | 管理员**批量粘贴**公众号链接，逐条抓取正文                         | **否**   |
| `wechat_sync`   | 走微信公众号 API 批量拉取（可插拔 Provider，未配置则降级并给提示） | 是       |

- **抓取来的活动一律先入草稿。** 正文里的时间地点是按正则尽力识别的，会识别错；
  如果直接发布，一个错日期就会以「确定」的样子展示给学生。管理员核对后再一键发布。
- **草稿对学生不可见**，包括单条读取（返回 404 而不是 403 —— 403 会泄露
  「这里有一个你看不到的东西」）。查询参数 `include_unpublished` 对非管理员**不生效**，
  否则一个参数就能绕过发布流程。
- 「即将开始 / 进行中 / 往期」按时间筛选。**没有结束时间的活动按「当天结束」处理**，
  而不是「永远进行中」—— 后者会让 2020 年的活动在 2025 年仍显示为进行中。
- 对话助手也能查：`list_activities` 工具，同样只返回已发布的活动。

### 最新消息

- 游客和登录读者均可浏览图书馆官网的最新资讯、通知公告与讲座信息；后端每小时同步，管理员可手动触发。
- 新抓取的文章经 AI 内容审核后才公开并供 `search_latest_news` 检索；审核失败时保留待审，管理员可编辑、发布或撤下。
- 页面和对话引用保留图书馆官网文章链接，可直接打开原文；未发布内容不会进入读者查询或 Agent 检索。

#### 导入后的 AI 整理

导入只负责把正文抓下来（快）；**AI 整理在后台跑**（一条 8–20 秒），
一次调用同时完成两件事：

|              | 做什么                                                                                      |
| ------------ | ------------------------------------------------------------------------------------------- |
| **重排正文** | 修 OCR 错字、修复被硬换行切断的句子、正确分段、去掉「点击上方蓝字关注」这类推广语与页眉页脚 |
| **抽取字段** | 开始/结束时间、地点、主办方、类型、一句话摘要                                               |

**每个字段都要求 AI 给出原文依据，并回填校验。** 依据片段必须逐字出现在原文里
（做空白归一化，所以跨硬换行的正确依据不会被误判）。这是绊线而不是证明：它挡得住
「编一个日期并顺手编一句依据」，挡不住「引用真实文字但理解错了」—— 后者需要人工核对。

**依据通不过校验的字段会被自动降级为草稿**（值保留，不清空），
所以一个追溯不到出处的时间不会未经核对就展示给学生。管理员在详情里能看到每个字段的
原文依据与置信度，核对后一键发布。

原文永远保留在 `content_raw` 里，AI 的改写不会销毁来源。

### 图书检索 & 规章管理（支持 OPAC 集成）

- 多字段搜索（**书名 / 作者 / ISBN / 索书号 / 书目记录号**）+ 物理位置。
- **架位回退**：中文图书馆按索书号排架，因此无独立架位记录时直接显示「按索书号 X 排架」。
- **真实 OPAC 对接**：设 `BOOK_DATA_SOURCE=online` 后，图书查询实时路由到真实 OPAC API。
- 管理员可增删改本地图书与规章制度。

### 知识库（管理员）

- 创建/编辑/删除条目，PDF 上传自动向量化，微信公众号文章导入。
- 大文档走 DeepSeek 精炼 + 结构化拆分，每个条目对应 **1 个向量**。
- PDF 处理失败会标记 `failed`，不会静默成功。
- **导入公众号文章**时会检测「环境异常」验证页并拒绝入库（微信对非浏览器请求返回 HTTP 200 的验证页）。

### 借阅管理

- 个人借阅记录查看；管理员可管理全部记录并确认归还（归还同时释放 `Book.status`）。

### 管理仪表盘（管理员）

- 概览统计、图书管理、用户管理（含重置密码）、借阅管理。

---

## API 端点一览

共 **108 个**端点，17 个路由模块。

| 前缀                          | 端点数 | 认证             | Admin  |
| ----------------------------- | ------ | ---------------- | ------ |
| `/api/v1/health`              | 1      | 否               | —      |
| `/api/v1/auth`                | 1      | 否               | —      |
| `/api/v1/chat`                | 6      | 可选（游客）     | —      |
| `/api/v1/books`               | 4      | 可选（游客）     | —      |
| `/api/v1/regulations`         | 7      | GET 可选，CUD 需 | CUD 需 |
| `/api/v1/borrowing`           | 1      | 是               | —      |
| `/api/v1/knowledge`           | 10     | **是**           | 是     |
| `/api/v1/memory`              | 8      | 是               | —      |
| `/api/v1/persona`             | 4      | 部分公开         | —      |
| `/api/v1/community`           | 5      | 是               | 图谱需 |
| `/api/v1/special-collections` | 18     | 读需登录         | 写需   |
| `/api/v1/space`               | 8      | 是               | 重算需 |
| `/api/v1/insights`            | 4      | 是               | 是     |
| `/api/v1/analysis`            | 4      | 是               | 空间需 |
| `/api/v1/admin`               | 11     | 是               | 是     |
| `/api/v1/activities`          | 10     | 读需登录         | 写需   |
| `/api/v1/latest-news`         | 5      | 可选（游客）     | 同步需 |
| **合计**                      | **106** |                 |        |

Swagger 文档：`http://127.0.0.1:8000/docs`

---

## 权限矩阵

| 角色   | 可见页面                                           | 权限                                              |
| ------ | -------------------------------------------------- | ------------------------------------------------- |
| 游客   | 智能对话、图书检索、规章查询、特藏数字人文（4 页） | 浏览和对话，不持久化                              |
| 学生   | 上述 + 借阅记录、学习社群、空间使用（7 页）        | 查看 + 对话 + 个性化                              |
| 管理员 | 全部 **15 个页面**                                 | 全部操作（含知识库/规章/图书/用户/借阅/馆藏分析） |

> 登录页不是独立路由：`/login` 会跳转到 `/chat`，登录通过导航栏弹窗完成（`?login=1`）。

---

## 环境变量

完整清单见 [`backend/.env.example`](backend/.env.example)。常用的：

| 变量                        | 默认值                                             | 说明                                                                                     |
| --------------------------- | -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `LLM_PROVIDER`              | `deepseek`                                         | 对话 Provider：`deepseek` 或 `ollama`                                                    |
| `DEEPSEEK_API_KEY`          | (无)                                               | 必填（`LLM_PROVIDER=deepseek` 时）                                                       |
| `DEEPSEEK_MODEL`            | `deepseek-flash`                                   | 注意 `deepseek-v4-flash` 是已退役别名                                                    |
| `DEEPSEEK_THINKING`         | `disabled`                                         | 思考模式，开启会使 `temperature` 失效并显著增加延迟                                      |
| `REFINE_PROVIDER`           | `deepseek`                                         | 文档精炼 Provider：`deepseek` 或 `ollama`                                                |
| `OLLAMA_BASE_URL`           | `http://localhost:11434`                           | Ollama 地址（嵌入始终用它）                                                              |
| `EMBEDDING_MODEL`           | `bge-m3`                                           | 本地嵌入模型                                                                             |
| `RERANKER_MODEL`            | `BAAI/bge-reranker-v2-m3`                          | 本地重排模型                                                                             |
| `RAG_RERANK_ENABLED`        | `1`                                                | 设为 `0` 完全关闭重排（检索 ~0.3s，仅按向量相似度排序）                                  |
| `RAG_RERANK_MAX_CANDIDATES` | `8`                                                | 送入重排器的候选上限；CPU 上约 1.6s/候选，8→约 12s，4→约 6s                              |
| `RAG_TOP_K`                 | `10`                                               | 向量召回条数                                                                             |
| `RAG_RERANK_TOP_K`          | `5`                                                | 重排后保留条数                                                                           |
| `HF_HOME`                   | `backend/data/hf_cache`                            | 模型缓存目录（全局 `~/.cache/huggingface` 在部分 Windows 上不可写）                      |
| `HF_ENDPOINT`               | `https://hf-mirror.com`                          | **默认国内镜像**；`off` 切回官方                                                        |
| `SECRET_KEY`                | (自动生成)                                         | 留空时生成并保存到 `data/.secret_key`；生产必须显式设置                                  |
| `DATABASE_URL`              | 留空 → `<backend>/data/library.db`（**绝对路径**） | **仅支持 SQLite**；其他方言启动即报错。**不要手写成相对路径** —— 那样库文件会随 cwd 变化 |
| `BOOK_DATA_SOURCE`          | `db`                                               | 图书数据源：`db` 本地库，`online` 真实 OPAC                                              |
| `CATALOG_API_BASE`          | `http://catalog.xujc.com`                          | `BOOK_DATA_SOURCE=online` 时的 OPAC 地址                                                 |
| `SEARCH_PROVIDER`           | `bocha`                                            | 联网搜索：`bocha`／`baidu`／`searxng`／`none`                                            |
| `BOCHA_API_KEY`             | (无)                                               | 博查搜索 Key（`SEARCH_PROVIDER=bocha` 时）                                               |
| `BAIDU_API_KEY`             | (无)                                               | 百度千帆 Key（`SEARCH_PROVIDER=baidu` 时）                                               |
| `CORS_ORIGINS`              | `http://localhost:5173,http://127.0.0.1:5173`      | 前端跨域来源                                                                             |
| `MAX_UPLOAD_SIZE_MB`        | `50`                                               | 上传大小上限                                                                             |

---

## 开放数据导入

大赛附件提供 9 份数据集（约 410 万行）。导入工具是
[`backend/scripts/import_lib_data.py`](backend/scripts/import_lib_data.py)：

```bash
--dataset scholars     # 学者库 → 特藏「红树学人档案」+ 知识图谱
--dataset books        # 图书数据.csv → 真实馆藏目录
--dataset borrowings   # 图书借阅数据 → 分类级需求洞察
--dataset space        # 座位 / 研讨室 / 门禁 → 空间使用洞察
--dataset all
```

**已导入规模**：10,417 位学人 + 约 40 万条关系、453,233 册馆藏目录、6 条馆藏洞察、
空间与备考数据 290,221 行（座位 49,466 / 研讨室 17,429 / 门禁 165,656 / 入馆人次 40,000 / 备考联盟 17,670）。
（关系条数会随重跑导入略有变化 —— 导入对每个学者是**替换**三元组，不是累加。）

几点必须知道的事实：

- **读者标识是匿名化占位值，不是真实主键。** 读者数据 56,817 行只有 5,183 个唯一 ID
  （复用 11×），78.1% 的 ID 对应多个院系。因此**个性化、兴趣图谱、生命周期无法用这份数据验证**，
  只能用真实登录用户。书、空间、时间、论文维度是真实可用的。
- **知识图谱不调用 LLM。** 学者库的关系本来就是列（作者/单位/期刊/日期），
  由 `build_triples()` 确定性生成，`confidence="high"` 且带精确 `source_span`。
  LLM 抽取留给非结构化语料（公众号文章、PDF 正文）。
- **两个解析陷阱**（已由 `tests/test_lib_data.py` 锁住）：
  1. 作者单位里机构在 `[...]` **之后**，方括号内是作者名；
  2. 「论文分类」是**文献类型**（Article/Review/…），不是学科分类。
- **借阅数据与馆藏目录索书号交集仅 0.8%**（不同时期快照），所以采购缺口只能说
  「U 类需求 2.64×」，**不能**说「某本书需求高」。
- **导入是幂等的**（`source_url = "libdata:scholar:<规范化名>"`），重复运行是更新而非重复插入。
- **导入后需要补建特藏向量索引**（导入本身不建）：
  `POST /api/v1/special-collections/reindex`，或调用
  `special_collection_service.reindex_items()`。10,417 条约需 25 分钟（约 8 条/秒）。
- **原始数据不入库**：`lib-data/`（约 107 MB）已在 `.gitignore` 中。

### 演示数据（可选）

开放数据里的读者标识是匿名占位值，**无法与登录账号关联**（实测 JOIN 命中 0 条），
所以「个人阅读画像」这类功能在真实数据上没有足够样本。用生成器补齐：

```bash
cd backend
.venv/Scripts/python.exe scripts/generate_demo_data.py --students 300 --borrowings 120
.venv/Scripts/python.exe scripts/generate_demo_data.py --reset      # 一键清除
```

生成的是**演示数据，不是真实读者行为**，页面上应如实标注。借阅记录引用
**真实馆藏**书目，且每个虚拟读者被赋予主修方向、时段偏好与兴趣漂移 ——
纯随机的记录里没有可分析的模式，画像功能会显得毫无价值。

所有虚拟用户以 `demo_` 开头，`--reset` 只删除他们，**不触碰**真实的 453K 馆藏、
10,417 条学者档案与空间数据。

---

## 联网搜索：摆脱容器依赖

联网搜索是可插拔 Provider，全部是纯 HTTP 调用，不需要 Docker：

| Provider  | 免费额度           | 申请地址                             |
| --------- | ------------------ | ------------------------------------ |
| `bocha`   | 1000 次/3 个月试用 | https://open.bochaai.com/            |
| `baidu`   | 100 次/天          | https://cloud.baidu.com/doc/qianfan/ |
| `searxng` | 自建免费           | 需自行部署，非必需                   |

未配置凭据时，联网搜索工具返回明确提示，而不是抛异常或静默失败。

---

## 开发与测试

```bash
cd backend
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt -r requirements.txt
.venv/Scripts/python.exe -m pytest -q                    # 667 个离线测试，不联网、不依赖 Ollama
.venv/Scripts/python.exe -m ruff check                   # 静态检查（app + tests）
.venv/Scripts/python.exe -m ruff format --check          # 格式检查
```

测试覆盖：文档清洗与 JSON 解析、搜索 Provider 响应映射与降级、Provider 选择与 fail-fast、
反馈标题匹配、**工具注册表漂移防护（断言工具名集合，且每个工具都出现在提示词的「场景 → 工具速查」表里）**、
生命周期阶段推导、兴趣图谱与余弦相似度、人格构建、开放数据解析（含上述两个陷阱）、
公众号验证页拦截、**图书编号（索书号/记录号）检索与架位回退**。

---

## 部署

原生部署（无需 Docker）请参阅 **[DEPLOY.md](DEPLOY.md)**：

- 单机原生部署（Windows / Linux）
- Nginx 反向代理（示例见 [`frontend/nginx.example.conf`](frontend/nginx.example.conf)）
- systemd 服务单元
- 环境变量与模型 / API Key 准备
- 备份与故障排查

---

## 项目结构

```
ai-library-ollama/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI + lifespan
│   │   ├── config.py            # 配置常量（env-driven；HF_HOME 必须在这里设置）
│   │   ├── lib_data.py          # lib-data/ 目录布局的唯一来源（不要在别处拼文件名）
│   │   ├── cli/support.py       # 脚本共用工具（输出、子进程、路径、API 调用）
│   │   ├── database/            # session(SQLite/WAL)、models(29 张表)、chroma(3 个 collection)
│   │   ├── routers/             # 17 个路由模块（108 个端点）
│   │   ├── services/            # 24 个服务：agent、llm_factory、rag、document、
│   │   │   │                    #   memory、lifecycle、interest_graph、promotion、
│   │   │   │                    #   special_collection、collection_insight、lib_data…
│   │   │   └── search/          # 可插拔联网搜索 Provider
│   │   ├── prompts/             # 系统提示 + 工具指导 + 人格 + 文档精炼提示
│   │   ├── tools/               # 15 个 LangChain @tool (+ common/registry)
│   │   ├── schemas/             # 14 个 Pydantic v2 模块
│   │   └── utils/               # auth、chunker、sse、context、sql、json_extract
│   ├── scripts/                 # 数据与运维脚本（见下）
│   ├── tests/                   # 26 个离线 pytest 模块
│   ├── requirements.txt         # 仅直接依赖（下界约束）
│   ├── requirements-dev.txt     # ruff / pytest
│   ├── run.py                   # uvicorn 入口（日志轮转）
│   ├── seed_data.py             # 示例馆藏 / 管理员 / 知识条目 / 规章
│   └── pull_models.py           # 拉取本地模型（仅 ollama/嵌入/重排需要）
├── frontend/
│   ├── scripts/                 # 图模型 / Cytoscape / 组件渲染的前端守卫（npm run verify）
│   └── src/
│       ├── views/               # 15 个页面
│       ├── components/          # layout / chat / common / knowledge / special
│       ├── stores/              # 5 个 Pinia Store
│       ├── api/                 # 16 个 API 模块
│       ├── composables/         # useSpeech（Web Speech API）
│       └── router/              # 路由 + 守卫
├── lib-data/                    # 图书馆开放数据（gitignored，约 107 MB，ASCII 布局见 backend/app/lib_data.py）
├── AGENTS.md                    # AI 助手指南（唯一事实源）
├── DEPLOY.md                    # 唯一部署文档（原生部署 + 反向代理 + systemd）
├── start.py                     # 一键启动：环境 → 依赖 → 数据 → 前后端
└── README.md
```

`backend/scripts/` 下的脚本：

| 脚本 | 作用 |
| ---- | ---- |
| `init_demo.py` | 演示数据总入口，结束时逐项核对每个功能是否真的有数据 |
| `seed_data.py` | 示例馆藏 / 管理员 / 知识条目 / 规章（不需要 Ollama） |
| `seed_demo.py` | 把每个功能都填满演示数据；`--reset` 只删自己造的行 |
| `fetch_demo_sources.py` | 从 Wikidata 抓取闽南语料（需联网，只需跑一次） |
| `import_lib_data.py` | 图书馆开放数据导入 CLI（scholars / books / borrowings / space / all） |
| `migrate_lib_data_layout.py` | 把 `lib-data/` 迁移到 ASCII 布局（默认试运行） |
| `verify_demo_seed.py` | 填充 / 幂等 / 重置 的完整循环验证，并比对真实数据是否被改动 |
| `check_docs.py` | 文档计数与实际代码的一致性检查 |
| `generate_demo_data.py` | 虚拟读者与行为的**生成函数**（由 `seed_demo.py` 调用，不是命令行入口） |

详细文档见 [`backend/README.md`](backend/README.md) 与 [`frontend/README.md`](frontend/README.md)。

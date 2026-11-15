# AI 智慧图书馆系统

基于大语言模型与 RAG 的智能图书馆助手，覆盖图书检索、规章查询、个性化推荐、长期记忆与联网补充，并面向“设计 2030 年的图书馆”场景，提供虚拟馆员人格、全生命周期服务、特藏数字人文与馆藏分析能力。产品定位与数据依据见 [DESIGN.md](DESIGN.md)。

对话默认接入 **DeepSeek 在线 API**，可切换为本地 Ollama 离线运行；向量化与重排固定使用本地模型，以控制成本。

> **演示安全边界**：默认管理员 `admin / 123456`、无 TLS、令牌存于浏览器本地，仅适用于本机或隔离内网演示。绑定非 loopback 地址时必须显式设置 `ALLOW_INSECURE_DEPLOYMENT=true`，否则后端拒绝启动。公网部署前必须改密、禁用种子管理员并补 TLS。历史泄露的 Bocha / DeepSeek Key 已于 2026-10-27 轮换并吊销。API 文档默认关闭，需要时设 `ENABLE_API_DOCS=true`。

---

## 技术栈

| 层       | 技术                                                                                                   |
| -------- | ------------------------------------------------------------------------------------------------------ |
| 对话模型 | `deepseek-flash`（DeepSeek API，默认）／`qwen3.5:4b`（Ollama，可选）                                   |
| LLM 编排 | LangChain + LangGraph（ReAct Agent，31 个工具）                                                        |
| 向量化   | `bge-m3`（Ollama 本地嵌入）                                                                            |
| 重排     | `bge-reranker-v2-m3`（本地 CrossEncoder）                                                              |
| 向量库   | ChromaDB（嵌入式持久化，3 个 collection）                                                              |
| 业务库   | SQLite + SQLAlchemy async（38 张表，仅支持 SQLite）                                                    |
| 后端框架 | FastAPI + Uvicorn（Python 3.12+）                                                                      |
| 认证     | JWT (HS256) + bcrypt                                                                                   |
| 联网搜索 | 可插拔 Provider：大陆部署可选博查／百度千帆；图片搜索使用百度千帆图片模态；网页抓取复用 DeepSeek Fetch |
| 前端框架 | Vue 3 + Vite + Pinia + Vue Router（20 个页面）                                                         |

---

## 快速启动

### 一键启动

```bash
python start.py
```

脚本按顺序执行以下五步；已就绪的步骤会自动跳过：

1. 检查环境（Python 3.12+ / Node 20.19+ / npm / Ollama；缺 `bge-m3` 时告警，可运行 `pull_models.py` 补齐，不自动拉取）
2. 安装依赖（创建 `backend/.venv`、执行 `pip install`、`npm ci --allow-remote=all`）
3. 生成演示数据并建立向量索引（示例馆藏 / 虚拟用户 / 中文特藏 / 社群 / 展线 / 推广 / 活动）
4. 启动前后端
5. 打印访问地址与演示账号

| 参数             | 作用                                                              |
| ---------------- | ----------------------------------------------------------------- |
| `--full`         | 数据使用完整档：额外导入约 410 万行真实开放数据（需 `lib-data/`） |
| `--reset`        | 强制重建演示数据（幂等，不修改真实数据）                          |
| `--no-install`   | 跳过依赖检查                                                      |
| `--backend-only` | 仅启动后端                                                        |

仅生成数据、不启动服务：

```bash
cd backend
.venv/Scripts/python.exe scripts/init_demo.py            # 轻量档，约 1-2 分钟
.venv/Scripts/python.exe scripts/init_demo.py --full     # 含真实开放数据，约 3-5 分钟
```

`init_demo.py` 结束时会逐项核对每张功能表是否确实包含数据，而非仅报告脚本执行成功。

### 手动分步

```bash
# 1. 后端依赖（虚拟环境位于 backend/.venv，不在项目根目录）
cd backend
python -m venv .venv                                              # 如尚未创建
.venv/Scripts/python.exe -m pip install -r requirements.txt -c constraints.txt  # Windows
# .venv/bin/pip install -r requirements.txt -c constraints.txt                  # Linux/macOS

# 2. 配置对话 Provider：在 backend/.env 写入 DEEPSEEK_API_KEY=sk-xxxxxxxx
#    Key 申请：https://platform.deepseek.com/
#    不接 DeepSeek 时设 LLM_PROVIDER=ollama，改用本地模型离线运行。

# 3. 灌入示例数据（无需 Ollama；向量化失败会告警并跳过）
.venv/Scripts/python.exe seed_data.py

# 4. 启动后端（http://127.0.0.1:8000；Swagger 默认关闭，需设 ENABLE_API_DOCS=true 并重启后访问 /docs）
.venv/Scripts/python.exe run.py
```

```bash
# 5. 启动前端（http://localhost:5173）
cd frontend
npm ci --allow-remote=all && npm run dev
```

> 请使用 `.venv/Scripts/python.exe`，不要使用 `py` 或系统 `python`。  
> `.venv/pyvenv.cfg` 中为 `include-system-site-packages = false`，系统解释器会直接报  
> `ModuleNotFoundError: No module named 'dotenv'`。
>
> `start.py` 启动后打印的接口文档地址同样受 `ENABLE_API_DOCS` 控制；默认 `false` 时该地址不可访问，需先设为 `true` 并重启。

如需为每个功能填充演示数据（中文特藏 / 社群 / 策展 / 推广 / 记忆 / 活动），请在启动后端前追加 `scripts/seed_demo.py`。向量索引不会随数据写入自动建立，需要调用：

- `POST /api/v1/knowledge/reindex-all`
- `POST /api/v1/regulations/reindex-all`
- `POST /api/v1/special-collections/reindex`

`start.py` 与 `init_demo.py` 已包含这一步。

**测试账号**：

| 账号       | 密码     | 角色   | 说明                                   |
| ---------- | -------- | ------ | -------------------------------------- |
| `admin`    | `123456` | 管理员 | 完整权限                               |
| `student1` | `123456` | 学生   | 张三，软件工程，偏好科幻/编程          |
| `student2` | `123456` | 学生   | 小孙，研一，汉语言文学系，中国古代文学 |

> `seed_data.py` 仅在数据库为空时插入数据；重复运行会提示“已有 N 本图书，跳过”。
> **以上账号只用于本地演示。** 任何可被非本机访问的部署都必须先修改 `admin` 密码，
> 并移除或禁用示例学生账号。

---

## 功能

### 智能对话

- 自然语言图书检索、规章查询、借阅咨询、热门/馆员推荐、读者账户与学习社群，共 31 个工具（见下文）。
- 歧义需求可用选择表单生成结构化补充消息；找书流程用可操作步骤卡；网页图片可搜索或从抓取页面提取，并显示可核对的来源。
- **SSE 流式通信**：前端使用原生 `fetch` 与 `AbortController`，支持精确中断。
- **三个提问开关**（位于输入框内，与页头“设置”中的长期偏好分开）：
  - **深度思考**：本轮启用模型推理，命中另一张编译好的图；
  - **联网搜索**：本轮允许模型检索馆藏与规章之外的信息，并可抓取网页正文；要求标注来源；
  - **附件**：支持图片（JPEG / PNG / GIF / WebP）与 `PDF` / `DOCX` / 纯文本，单条消息最多 4 个；
    图片以原生内容块发送，文档默认在服务端抽取正文（`ATTACHMENT_PARSER=deepseek` 时改为上传
    Files API、以 `input_file` 块透传）；仅对当次消息有效，原件保留在本地并可下载。
- **思考过程可见**：思考与工具调用按发生顺序交错显示为一条时间线；回答开始后自动收起，可手动展开回看。思考内容与耗时随消息落库，刷新后仍可见。
- **引用溯源**：RAG 命中时推送 `sources` 帧；回答下方展示“参考 N 条来源”（题名、所属集合、分类、来源），随消息落库，刷新后仍可见。联网搜索/抓取的网页也进入参考来源，单独归入「网络来源」组并标注「外链」。
- **结构化书目卡片**：推荐、书目检索与馆藏位置查询由工具发布结构化结果，回答下方渲染书目卡片（作者、分类、索书号、架位与复本状态）；推荐条目内嵌“感兴趣 / 不感兴趣”反馈。卡片字段不经过模型生成，正文只保留概括。在线卡片对可见条目按需查询复本并显示馆藏数量 / 无馆藏。在线荐书按入藏日期排序并排除期刊/报纸。
- **会话标题由模型生成**：首轮结束时概括出不超过 16 字的标题，与回答并发执行，不抬高首字延迟；模型不可用时退回首句截断，标题永不为空。
- **会话管理**：会话按 置顶 / 今天 / 昨天 / 7天内 / 更早 分组；支持行内重命名、置顶与「选择对话」多选批量置顶/删除。重命名不会改变会话活跃时间。头像点击后弹出个人面板，集中提供个人资料、修改密码、长期记忆与退出登录。
- **长期记忆**：跨会话持久化读者画像、偏好标签（带权重）、自定义记忆与阅读偏好；记忆工具在工具内部直接落库。`/memory` 页面支持：
  - 新建/编辑/停用/删除自定义记忆（事实 / 偏好 / 目标 / 不喜欢），启用的条目会注入对话上下文；
  - 维护阅读偏好（常用分类、作者、体裁、语言、备注）；
  - 按借阅记录重新生成偏好标签，只替换由借阅派生的那一类；
  - 清除最近推荐记录，只删除当前用户自己的推荐与推荐反馈记录；
  - 清空全部记忆（偏好标签 + 自定义记忆 + 阅读偏好 + 记忆条目）。
- **游客模式**：未登录可浏览图书、规章、最新消息、特藏与阅读活动档案，并可体验对话。游客会话不落库，回合结束即清理检查点，因此没有标题。

#### 工具清单

| #   | 工具                            | 用途                                             |
| --- | ------------------------------- | ------------------------------------------------ |
| 1   | `get_current_datetime`          | 当前日期时间（北京时间）                         |
| 2   | `search_books`                  | 图书检索（书名/作者/ISBN/索书号/书目记录号）     |
| 3   | `get_book_detail`               | 图书详情（含同类推荐）                           |
| 4   | `get_book_location`             | 图书物理位置（编号优先，书名回退并说明）         |
| 5   | `recommend_books`               | 馆藏推荐（类别/关键词）                          |
| 6   | `search_knowledge_base`         | 知识库与规章检索，由 `scope` 参数限定集合        |
| 7   | `search_web`                    | 联网搜索（可插拔 Provider）                      |
| 8   | `fetch_web_page`                | 读取网页 Markdown 正文（DeepSeek Fetch）         |
| 9   | `remember_user_preference`      | 记录偏好到长期记忆                               |
| 10  | `log_recommendation_feedback`   | 记录推荐反馈                                     |
| 11  | `generate_reading_promotion`    | 生成书评 / 荐书文案 / 读书会策划（基于真实馆藏） |
| 12  | `search_special_collections`    | 特藏检索（与通用知识库分开的独立 collection）    |
| 13  | `get_collection_insights`       | 馆藏分析（采购建议 / 闲置盘点 / 编目重复）       |
| 14  | `get_space_utilization`         | 空间使用（高峰 / 区域 / 时段 / 研讨室）          |
| 15  | `list_activities`               | 查询已发布的图书馆活动                           |
| 16  | `search_latest_news`            | 检索已审核发布的官网资讯、通知与讲座             |
| 17  | `get_book_highlights`           | 热门榜、馆员推荐与新书快报（读取同步快照）       |
| 18  | `list_reading_activities`       | 按专题检索官网阅读活动档案                       |
| 19  | `get_my_borrowing`              | 当前读者的借阅记录、应还日期与状态               |
| 20  | `get_my_reading_profile`        | 当前读者的确定性阅读画像                         |
| 21  | `find_reading_peers`            | 兴趣相近的学习伙伴撮合                           |
| 22  | `list_reading_communities`      | 阅读兴趣社群与可见成员                           |
| 23  | `get_activity_detail`           | 已发布活动的详情与报名信息                       |
| 24  | `get_latest_news_detail`        | 已发布官网消息全文                               |
| 25  | `get_special_collection_detail` | 未归档特藏的著录与正文                           |
| 26  | `get_scholar_profile`           | 红树学人的论文、机构与同机构学者                 |
| 27  | `list_special_exhibitions`      | 已发布的特藏数字展览                             |
| 28  | `get_special_exhibition_detail` | 已发布特藏展览的叙事、章节与展项                 |
| 29  | `ask_user`                      | 需求歧义时展示选项表单并组织提交消息             |
| 30  | `search_web_images`             | 百度千帆图片搜索与来源卡片                       |
| 31  | `get_library_workflow`          | 展示可操作的找书流程卡                           |

#### 虚拟馆员人格

三套人格各自声明服务场景与多模态能力：

- **厦小嘉**：全能参考咨询；
- **嘉小书**：阅读陪伴；
- **南扬**：学术支持。

人格通过系统提示词定义。每个人格编译一张独立的 LangGraph 图，共享模型、工具、checkpointer 与 store。

多模态语音采用**双引擎**，由 `SPEECH_PROVIDER` 决定（默认 `auto`）：配置了 `DEEPSEEK_API_KEY`
时走服务端 **DeepSeek ASR 整段转写 + WebSocket 流式 TTS**，音频经后端转发到 DeepSeek；
`auto` 且没有 Key 时回退浏览器 **Web Speech API**（零密钥，音频不出本机），显式设为 `browser`
则强制浏览器引擎；显式设为 `deepseek` 但缺 Key 时两端都不提供引擎，语音入口直接隐藏。
引擎由能力探测决定入口是否显示，不支持的浏览器不出现麦克风与朗读按钮。
服务端对单次朗读限制 1 万计费字符与 64 KiB 文本，语音请求与对话限流分桶。

#### 全生命周期服务

按 `User.grade` 推导生命周期阶段（新生 / 大二 / 大三 / 大四 / 研究生 / 教师 / 校友 / 通用读者，共 8 个），每轮对话注入该阶段的服务重点。年级同时接受入学年份（`2024`、`2024级`、`24`）与标签（`大三`、`研一`、`校友`）。

### 个性化推荐

- 结合院系、专业、借阅记录与偏好标签生成推荐关键词，链路为推荐 → 兴趣 → 详情展开 → 反馈记录。
- 反馈匹配该用户最近 20 条推荐记录，据此更新偏好权重。

### 兴趣图谱与学习社群

以偏好标签、借阅类目与历史检索词经 `bge-m3` 向量化后计算余弦相似度，产出学习伙伴撮合与可解释的社群聚类：每个社群锚定一个可命名主题，成员按到主题质心的相似度确定。管理员侧提供 ECharts 兴趣分析面板（主题热度、院系 × 主题热力图、读者—主题关系）；同好边按相似度从高到低限流，每人最多 3 条且默认隐藏，避免几十位读者被连成完全图。嵌入不可用时退化为标签重叠度，并在响应中标注。

### 特藏数字人文

围绕闽南地方文献、红树学人档案与语言文化资料：

- **独立表与独立 Chroma collection**，特藏检索不被通用 FAQ 文本稀释。
- 同时提供**语义检索**与**结构化检索**；页面按“特藏展厅 / 知识图谱 / 线上策展”组织，支持 `?tab=` 深链。
- **首屏按需加载**：列表不返回正文，图谱渲染引擎只在打开图谱 tab 时加载；`graph/stats` 的聚合走 `item_id` 索引。
- **知识图谱**：`(主体, 关系, 客体)` 三元组，每条带 `source_span` 原文依据；重新抽取是**替换**而非追加。图谱约 40 万条边，单次响应上限 1000，因此提供按关系类型、聚焦实体、聚焦关键词、每页边数三档筛选。关键词同时对应活跃实体时按实体自我网络显示，避免同一个词点开后看到规模完全不同的两张图；关系列表用 `→` / `←` 标明出边与入边；聚焦视图与小图直接在连线上标注关系名，大图悬停或选中时显示。
- **实体对齐与关系融合**：简繁/敬称/人工别名统一到规范名，同一关系合并为一条边并保留全部出处；聚焦“陈嘉庚”会返回他在不同特藏资料中的关键词、类别与关系，不再按单条资料切碎。
- **虚拟策展**支持“策展主题 + 策展说明”，生成包含章节、展项、标签、关联图谱节点与版式说明的草稿；只能引用候选清单内的 `item_id`，虚构条目会被丢弃。每档已发布展览有独立页面（`/special/exhibition/:id`），按章节呈现展项与官网、图书馆、维基数据等来源。管理员可发布、转草稿、归档与删除。
- **红树学人档案**按可配置主题规则裁剪论文、归档低相关学人；先备份后写库，可回滚。管理员在特藏页的“档案管理”中可增删改条目、重新抽取关系、归档或恢复条目；新增/编辑走弹窗，列表支持逐行多选、全选本页与批量归档/恢复/删除。归档筛选提供“正常 / 已归档 / 全部”，归档行显示原因与日期并可查看原文、恢复；编辑来源正文时旧关系一并清除。

### AI 辅导与馆藏分析

- **图书馆辅导问答**：以单一工具（`scope` 参数）同时覆盖知识库与规章制度。
- **馆藏分析**（管理员）：读取快照并展示采购建议、闲置盘点、编目重复与分类缺口。每条洞察带 `evidence` 数据依据与判定阈值，便于复核。需求侧缺口（分类缺口、热门题名）归开放数据导入所有。

### 空间使用分析

以开放数据中的五份空间类数据集回答**分布级**问题：

- **入馆高峰**：分时人流（165,656 次刷卡，18 个小时），识别高峰与低谷时段并给出排班建议。
- **座位区域分布**：区域 / 楼层 / 时段 / 状态四维统计（49,466 条预约），识别冷热区、超时签退率（5.8%）与预约未到率（4.5%）。
- **研讨室利用**：8 间房间的预约量与平均到组人数（17,429 条预约），标记低效房间。
- **到馆频次结构**：40,000 名读者的累计到馆分布（人均 94.8 次，中位数 24 次），使用集中在少数重度读者身上。
- **备考专区依据**：备考联盟登记（17,670 条）中超过四成学生重复登记，指向“按学期固定座位”而非时段制的需求缺口。

> **数据边界**：这是**历史快照**（座位 2022 年、研讨室 2018 年起、门禁 2024 年），**不是实时空位**。读者标识是匿名占位值，所有结论均为楼层 / 区域 / 时段 / 院系级分布。对话工具的回答与本文档保留这一边界说明。

### AI 解读层（空间解读 / 个人阅读画像）

**事实由确定性计算产出，AI 只写解读**：数字一律来自 SQL 聚合，大模型不生成任何数字。

- **空间解读**（管理员）：把 18 组聚合事实交给模型，产出针对本馆数据的分析与建议。
- **个人阅读画像**（读者本人）：只用该用户自己的借阅、偏好与推荐反馈。开放数据中的读者标识是匿名占位值、无法与账号关联，因此画像不含到馆 / 座位 / 研讨室数据，该边界随结果一起返回。

三条工程约束：

- **按钮触发，不自动调用**：一次 3–10 秒且真实计费，故生成走 `POST`、读取走 `GET`；
- **结果落库缓存**：以输入事实的哈希为指纹，数据一变旧解读即失效；
- **回填校验**：列出输出中出现、而输入事实中没有的数字，该机制是风险提示而非正确性证明。

### 活动中心

页面分「排期活动」与「阅读活动档案」两个视图：排期活动需登录，管理员可手动录入、公众号导入/同步并触发 AI 整理；阅读活动档案对游客开放，由官网内容同步生成。左侧导航只保留“活动中心”一项，旧地址 `/reading-activities` 会转到 `/activities?tab=reading`。

排期活动有三种来源，写入同一张表，页面上的展示、筛选与排序完全一致：

| 来源            | 说明                                                    | 需要凭据 |
| --------------- | ------------------------------------------------------- | -------- |
| `manual`        | 管理员在页面上手动录入或编辑                            | 否       |
| `wechat_import` | 管理员批量粘贴公众号链接，逐条抓取正文                  | 否       |
| `wechat_sync`   | 走微信公众号 API 批量拉取（未配置凭据时降级并给出提示） | 是       |

- **抓取内容一律先入草稿**：正文中的时间地点按正则尽力识别，可能识别错，管理员核对后再发布。
- **草稿对非管理员不可见**：单条读取返回 404 而不是 403；`include_unpublished` 参数对非管理员不生效——查询参数不能成为绕过发布流程的入口。
- “即将开始 / 进行中 / 往期”按时间筛选；**没有结束时间的活动按“当天结束”处理**，而不是“永远进行中”。
- 对话助手经 `list_activities` 查询时同样只返回已发布的活动。
- **笼统问“最近有哪些活动”时，助手先取当前北京时间，再在同一轮检索活动中心、官网最新消息与阅读活动档案**；展示时活动中心与官网消息合并为“近期活动与消息”，按日期排序、按标题去重并标来源；阅读活动档案仅在近期相关或用户明确问往期时单列，超过 30 天的文章标为往期，不冒充近期排期。
- **阅读活动档案**（活动中心「阅读活动档案」标签，兼容链接 `/activities?tab=reading`）汇集官网 20 个阅读专题的文章目录，采用“专题书架 + 按月档案列表”，支持关键词与分页；对话中可用 `list_reading_activities` 按专题检索。它展示的是**文章档案**，发布日期不是活动开始时间，报名与活动时间以原文为准。

导入后的字段抽取、正文重排与依据校验由后台执行，详见 [backend/README.md](backend/README.md) 与 [AGENTS.md](AGENTS.md)。

### 最新消息

- 游客与登录读者均可浏览图书馆官网的最新资讯、通知公告与讲座信息；后端每小时同步一次，管理员也可在页面显式触发。
- 新抓取的文章先为**待审**，由 AI 判断是否适合公开且不改写事实；AI 响应无法解析或正文抓取不足时继续待审。仅已发布记录可由公开端点与 `search_latest_news` 返回。
- 对非管理员，未发布消息的单条详情表现为 404，`include_unpublished` 不生效。
- 管理员可编辑、发布或撤下；撤下后立即从 Agent 检索中消失。
- 页面与对话引用保留官网原题名与原文链接，可直接打开。
- **详情页保留官网正文结构**：表格、图片、段落与列表都会显示；图片按文章 URL 补全，
  表格在窄屏可横向滚动。

### 官网内容同步（on 模式）

`ONLINE_DATA_MODE=on` 时，后端会定期把图书馆官网的公开内容同步进本地库；`off` 模式下这些任务全部关闭，页面使用演示数据并显示未启用状态。

| 官网栏目 | 写入位置     | 说明                                                                                                 |
| -------- | ------------ | ---------------------------------------------------------------------------------------------------- |
| 服务指南 | 知识库       | 书香速达、信息素养教育、学科服务、课题服务、自建数据库、共享平台、资源荐购；来源标记为「图书馆官网」 |
| 读者规章 | 规章制度     | 备考联盟座位、积分专座、座位管理、校外办证、积分规则、研讨室管理等；详情可跳转官网原文               |
| 阅读活动 | 阅读活动档案 | 20 个专题的官网文章；公众号文章只保留外链，不抓取正文                                                |

- 同步以官网 URL 为幂等键，重复执行是更新而非重复插入；管理员手工新建的条目不会被纳入官网同步。**同一官网条目在后台被人工修改后没有独立标记，下一轮仍可能被官网正文覆盖**（后续需补人工编辑标记）。
- 文章发布日期只作为文章时间，**不会写成活动开始时间**；单页抓取失败不中断整轮同步。
- 后端启动后立即同步一次，之后按配置间隔执行；也可手动运行 `python scripts/sync_official_content.py`。
- 同步内容保留官网链接与来源，便于读者核对原文。

### 图书检索与规章管理

- 多字段检索（书名 / 作者 / ISBN / 索书号 / 书目记录号）与物理位置查询。
- **架位回退**：中文图书馆按索书号排架，无独立架位记录时显示“按索书号 X 排架”。
- **OPAC 对接**：设 `BOOK_DATA_SOURCE=online` 后，对话工具与图书检索页都实时查询真实 OPAC；
  在线页隐藏本地分类、馆藏总数与“浏览全部馆藏”，详情展示 OPAC 复本状态。
  真实接口与实测语义见 [OPAC_API.md](OPAC_API.md)。
- **热门与馆员推荐**：后台定期同步 OPAC 热门榜与图书馆官网书单，检索首页可直接浏览；
  对话中的 `get_book_highlights` 读取同一份快照。抓取失败保留上次结果。
- 管理员可增删改本地图书与规章制度。

### 知识库（管理员）

- 条目增删改、PDF 上传自动向量化、微信公众号文章导入、官网服务指南同步（on 模式）。
- 大文档走 DeepSeek 精炼与结构化拆分，每个条目对应 1 个向量。
- PDF 处理失败标记为 `failed`，不会静默成功。
- 导入公众号文章时检测“环境异常”验证页并拒绝入库。

### 借阅管理

- 读者查看个人借阅记录；管理员管理全部记录并确认归还（归还同时释放 `Book.status`）。

### 同步管理（管理员）

独立页面 `/admin/sync`，左侧导航位于「管理仪表盘」上方；统一管理官网最新消息、OPAC 热门榜/官网书单、官网内容（服务指南/规章/阅读活动）与公众号 API。

- **配置可编辑并落库**：每个任务的开关、间隔与阅读回溯月数保存到 `sync_settings`，覆盖环境变量；保存后下一轮循环或重启生效。
- **运行记录统一展示**：`sync_runs` 保存通用任务运行结果，最新消息沿用 `latest_news_sync_runs`；面板按任务筛选，显示耗时、产出与错误。
- **手动触发在后台执行**：立即返回，面板轮询运行状态；同一任务运行中时拒绝重复触发。公众号触发每次最多拉取 10 篇草稿，不自动执行 AI 整理。
- **图表**：近 14 天运行趋势、最近运行状态分布、同步内容规模。
- `ONLINE_DATA_MODE=off` 时任务不会运行，触发返回 409；公众号 Provider 与凭据只从环境变量读取，面板不存储密钥。

### 管理仪表盘（管理员）

- 概览统计、图书管理、用户管理（含重置密码）与借阅管理。
- 索引管理：知识库 / 规章制度 / 特藏三类 Chroma 集合的状态图表、缺失与孤儿向量、指定索引重建、两种“先清空再重建”以及孤儿向量清理。重建任务在后台运行并显示进度。

---

## API 端点

共 158 个端点，分布在 22 个路由模块中。

| 前缀                          | 端点数  | 认证                         | Admin        |
| ----------------------------- | ------- | ---------------------------- | ------------ |
| `/api/v1/health`              | 3       | 否                           | —            |
| `/api/v1/auth`                | 3       | 登录公开，资料需登录         | —            |
| `/api/v1/chat`                | 12      | 会话需登录，消息可选（游客） | —            |
| `/api/v1/books`               | 6       | 可选（游客）                 | —            |
| `/api/v1/catalog`             | 6       | 可选（游客）                 | —            |
| `/api/v1/regulations`         | 8       | GET 可选，CUD 需登录         | CUD 需       |
| `/api/v1/borrowing`           | 1       | 是                           | —            |
| `/api/v1/knowledge`           | 11      | 是                           | 写需         |
| `/api/v1/memory`              | 12      | 是                           | —            |
| `/api/v1/persona`             | 2       | 部分公开                     | —            |
| `/api/v1/community`           | 5       | 是                           | 图谱与重算需 |
| `/api/v1/special-collections` | 26      | 读可选（游客）               | 写需         |
| `/api/v1/space`               | 8       | 是                           | 重算需       |
| `/api/v1/layout`              | 3       | 否                           | —            |
| `/api/v1/insights`            | 5       | 是                           | 是           |
| `/api/v1/analysis`            | 4       | 是                           | 空间解读需   |
| `/api/v1/admin`               | 19      | 是                           | 是           |
| `/api/v1/admin/sync`          | 3       | 是                           | 是           |
| `/api/v1/activities`          | 10      | 读需登录                     | 写需         |
| `/api/v1/latest-news`         | 5       | 可选（游客）                 | 同步与编辑需 |
| `/api/v1/reading-activities`  | 1       | 可选（游客）                 | —            |
| **合计**                      | **140** |                              |              |

Swagger 文档默认关闭。本地需要时在 `backend/.env` 设 `ENABLE_API_DOCS=true`，重启后访问
`http://127.0.0.1:8000/docs`；逐端点清单见 [backend/README.md](backend/README.md)，风格约定见
[API_STYLE.md](API_STYLE.md)。

---

## 权限矩阵

| 角色   | 可见页面                                                                                                                  | 权限                                                             |
| ------ | ------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| 游客   | 智能对话、图书检索、书目详情、规章查询、最新消息、特藏数字人文、特藏展览、学人档案、活动中心、来源详情、馆藏布局（11 页） | 浏览与对话；不持久化                                             |
| 学生   | 上述页面 + 借阅记录、长期记忆、学习社群、空间使用（15 页）                                                                | 查看、对话、个性化                                               |
| 管理员 | 全部 20 个页面                                                                                                            | 全部操作（含知识库、规章、图书、用户、借阅、馆藏分析、同步管理） |

> 登录页不是独立路由：`/login` 跳转到 `/chat`，登录通过导航栏弹窗完成（`?login=1`）。

---

## 环境变量

完整清单与逐项说明见 [`backend/.env.example`](backend/.env.example) 与 [DEPLOY.md](DEPLOY.md)。常用项如下：

`ONLINE_DATA_MODE` 是在线数据能力的总开关。`off`（默认）只使用本地 SQLite 与演示数据，忽略 OPAC、官网同步、热门榜同步、公众号 API 同步、联网搜索与网页抓取；`on` 才启用这些能力。它不改变对话模型 Provider，`LLM_PROVIDER` 仍单独配置。

| 变量                                     | 默认值                                            | 说明                                                                                           |
| ---------------------------------------- | ------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `ONLINE_DATA_MODE`                       | `off`                                             | 总开关：`off` 仅本地/演示数据，`on` 启用全部在线数据能力                                       |
| `LLM_PROVIDER`                           | `deepseek`                                        | 对话 Provider：`deepseek` 或 `ollama`                                                          |
| `DEEPSEEK_API_KEY`                       | (无)                                              | `LLM_PROVIDER=deepseek` 时必填                                                                 |
| `DEEPSEEK_MODEL`                         | `deepseek-flash`                                  | `deepseek-v4-flash` 是已退役别名                                                               |
| `DEEPSEEK_THINKING`                      | `enabled`                                         | 是否开放「深度思考」开关；开启后每轮默认仍不思考，用户手动切换                                 |
| `DEEPSEEK_REASONING_EFFORT`              | `high`                                            | 深度思考强度：`low` / `high` / `max`；思考时不传 `temperature`，延迟与成本增加                 |
| `DEEPSEEK_WEB_SEARCH_MODE`               | `api`                                             | 联网实现：`api` 直连 Search/Fetch；`server` 由 DeepSeek 服务端执行（联网轮次强制思考）         |
| `DEEPSEEK_SAFETY_CHECK`                  | `off`                                             | 内容安全审核：`off` / `low` / `high`；`high` 强制思考，对外服务建议开启                        |
| `DEEPSEEK_MAX_OUTPUT_TOKENS`             | `0`                                               | 单轮输出上限（token）；`0` 表示不显式限制                                                      |
| `REFINE_PROVIDER`                        | `deepseek`                                        | 文档精炼 Provider：`deepseek` 或 `ollama`                                                      |
| `OLLAMA_BASE_URL`                        | `http://127.0.0.1:11434`                          | Ollama 地址（嵌入始终用它）                                                                    |
| `EMBEDDING_MODEL`                        | `bge-m3`                                          | 本地嵌入模型                                                                                   |
| `EMBEDDING_TIMEOUT_SECONDS`              | `120`                                             | 单次嵌入调用超时上限，Ollama 挂住时不至于让检索整体排队                                        |
| `RERANKER_MODEL`                         | `BAAI/bge-reranker-v2-m3`                         | 本地重排模型                                                                                   |
| `RAG_RERANK_ENABLED`                     | `1`                                               | 设为 `0` 完全关闭重排（仅按向量相似度排序；检索约 0.1 s 量级，为本机参考值，视查询与设备而定） |
| `RAG_RERANK_MAX_CANDIDATES`              | `8`                                               | 送入重排器的候选上限；CPU 上 8 个约 1.4 s，4 个约 0.7 s；安装 CUDA 版 torch 后可降到约 0.1 s   |
| `RAG_TOP_K`                              | `10`                                              | 向量召回条数                                                                                   |
| `RAG_RERANK_TOP_K`                       | `5`                                               | 重排后保留条数                                                                                 |
| `HF_HOME`                                | `backend/data/hf_cache`                           | 模型缓存目录（部分 Windows 下全局缓存目录不可写）                                              |
| `HF_ENDPOINT`                            | `https://hf-mirror.com`                           | 默认国内镜像；设为 `off` 切回官方站点                                                          |
| `SECRET_KEY`                             | (自动生成)                                        | 留空时生成并保存到 `data/runtime/.secret_key`；生产必须显式设置                                |
| `DATABASE_URL`                           | 留空 → `<backend>/data/db/library.db`（绝对路径） | 仅支持 SQLite，其他方言启动即报错。不要手写成相对路径                                          |
| `BOOK_DATA_SOURCE`                       | `db`                                              | 图书数据源：`db` 本地库，`online` 真实 OPAC；`ONLINE_DATA_MODE=on` 时默认 `online`             |
| `OPAC_BASE_URL`                          | `http://catalog.xujc.com`                         | `BOOK_DATA_SOURCE=online` 时的 OPAC 地址                                                       |
| `LATEST_NEWS_SYNC_ENABLED`               | `1`                                               | 官网最新消息定时同步（仅 on 模式）                                                             |
| `LATEST_NEWS_SYNC_INTERVAL_HOURS`        | `1.0`                                             | 最新消息同步间隔（小时）                                                                       |
| `CATALOG_HIGHLIGHTS_SYNC_ENABLED`        | `1`                                               | 后台同步 OPAC 热门榜与官网书单快照（仅 on 模式）                                               |
| `CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS` | `6.0`                                             | 热门/推荐快照刷新间隔（小时）                                                                  |
| `OFFICIAL_CONTENT_SYNC_ENABLED`          | `1`                                               | 后台同步官网服务指南、读者规章与阅读活动档案（仅 on 模式）                                     |
| `OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS`   | `24.0`                                            | 官网内容同步间隔（小时）                                                                       |
| `OFFICIAL_CONTENT_MONTHS`                | `24`                                              | 阅读活动档案回溯月数（1–120）                                                                  |
| `SEARCH_PROVIDER`                        | `bocha`                                           | 联网搜索：`bocha`／`baidu`／`searxng`／`deepseek`／`none`（off 模式强制 `none`）               |
| `BOCHA_API_KEY`                          | (无)                                              | 博查搜索 Key（`SEARCH_PROVIDER=bocha` 时）                                                     |
| `BAIDU_API_KEY`                          | (无)                                              | 百度千帆 Key（`SEARCH_PROVIDER=baidu` 时）                                                     |
| `DEEPSEEK_SEARCH_API_KEY`                | (空 → 复用 `DEEPSEEK_API_KEY`)                    | DeepSeek Search / Fetch 独立 Key（可选）                                                       |
| `DEEPSEEK_SEARCH_BASE_URL`               | (空 → 复用 `DEEPSEEK_BASE_URL`)                   | 搜索 API 基址（可选）                                                                          |
| `DEEPSEEK_SEARCH_NEED_CONTENT`           | `0`                                               | 1 = 搜索直接返回网页正文（更长、更慢）                                                         |
| `DEEPSEEK_SEARCH_CONTENT_MAX_CHARS`      | `1200`                                            | `need_content=1` 时每条结果的正文上限                                                          |
| `DEEPSEEK_FETCH_ENABLED`                 | `1`                                               | 0 = 关闭 `fetch_web_page`；off 模式强制关闭                                                    |
| `WECHAT_SYNC_PROVIDER`                   | `none`                                            | `api` = 公众号 API 同步；off 模式强制 `none`                                                   |
| `DEEPSEEK_FETCH_TIMEOUT_SECONDS`         | `20.0`                                            | Fetch 超时（秒）                                                                               |
| `DEEPSEEK_FETCH_MAX_CHARS`               | `6000`                                            | 抓取正文注入模型的上限                                                                         |
| `CORS_ORIGINS`                           | `http://localhost:5173,http://127.0.0.1:5173`     | 前端跨域来源；写 `*` 会自动关闭 allow_credentials                                              |
| `MAX_UPLOAD_SIZE_MB`                     | `50`                                              | 上传大小上限                                                                                   |

同步任务的面板配置保存在 `sync_settings`，优先于上表的环境变量；`off` 模式只读本地数据，后台循环不会启动。

联网搜索的四个 Provider 均为纯 HTTP 调用；未配置凭据时工具返回明确提示，不抛异常：

| Provider   | 费用 / 额度                                                 | 申请地址                             |
| ---------- | ----------------------------------------------------------- | ------------------------------------ |
| `bocha`    | 1000 次/3 个月试用                                          | https://open.bochaai.com/            |
| `baidu`    | 100 次/天                                                   | https://cloud.baidu.com/doc/qianfan/ |
| `searxng`  | 自建免费                                                    | 需自行部署，非必需                   |
| `deepseek` | 5 元 / 1000 次成功请求（Search / Fetch 分别计费，QPS 各 5） | https://platform.deepseek.com/       |

---

## 开放数据导入

大赛提供的 9 份数据集（约 410 万行）由 [`backend/scripts/import_lib_data.py`](backend/scripts/import_lib_data.py) 导入：

```bash
--dataset scholars     # 学者库 → 特藏「红树学人档案」与知识图谱
--dataset books        # 馆藏目录 → 真实馆藏
--dataset borrowings   # 借阅数据 → 分类级需求洞察
--dataset space        # 座位 / 研讨室 / 门禁 → 空间使用洞察
--dataset all          # 全部导入（顺序有依赖：馆藏 → 借阅 → 空间 → 学者库）
```

**已导入规模**：10,417 位学人及其约 40 万条关系、453,255 册馆藏目录、空间与备考数据 290,221 行、18 条馆藏洞察（purchase 10 / idle 1 / duplicate 1 / category_gap 5 / borrowed_hot 1）；`library.db` 约 612.8 MiB（约 613 MB，642,592,768 字节）。关系条数会随重跑略有变化——导入对每位学者是**替换**三元组，不是累加。

四点执行须知：

- **读者标识是匿名化占位值，不是真实主键。** 读者数据 56,817 行只有 5,183 个唯一 ID，78.1% 的 ID 对应多个院系。因此个性化、兴趣图谱与生命周期**无法用这份数据验证**，只能用真实登录用户；书、空间、时间、论文四个维度真实可用。
- **知识图谱不调用 LLM。** 学者库的关系本来就是列，由确定性规则生成，每条带精确原文依据；LLM 抽取只用于非结构化语料（公众号文章、PDF 正文）。
- **借阅数据与馆藏目录的索书号交集仅 0.8%**（不同时期快照），因此采购缺口只能做分类级结论（如“U 类需求 2.64×”），不能说某本书需求高。
- **导入是幂等的**（学者以 `source_url` 规范化标记为外部键，馆藏以 `marc_no` 为唯一键），重复运行是更新而非重复插入。原始数据 `lib-data/` 约 107 MB，已在 `.gitignore` 中。

导入后需补建特藏向量索引：`POST /api/v1/special-collections/reindex`，10,417 条约需 25 分钟。

### 演示数据

开放数据中的读者标识无法与登录账号关联（实测 JOIN 命中 0 条），因此“个人阅读画像”这类功能在真实数据上没有足够样本，由生成器补齐：

```bash
cd backend
.venv/Scripts/python.exe scripts/seed_demo.py --students 300 --borrowings 120
.venv/Scripts/python.exe scripts/seed_demo.py --reset      # 一键清除
```

生成的是**演示数据，不是真实读者行为**，页面上如实标注。借阅记录引用真实馆藏书目，每个虚拟读者带主修方向、时段偏好与兴趣漂移，画像功能因此有可分析的模式。虚拟用户一律以 `demo_` 开头，`--reset` 只删除他们，不触碰真实的 453K 馆藏、学人档案与空间数据。

---

## 开发与测试

```bash
cd backend
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt -r requirements.txt -c constraints.txt
.venv/Scripts/python.exe -m pytest -q                    # 1508 个离线测试，不联网、不依赖 Ollama
.venv/Scripts/python.exe -m ruff check                   # 静态检查（app + tests）
.venv/Scripts/python.exe -m ruff format --check          # 格式检查
.venv/Scripts/python.exe scripts/check_docs.py           # 文档计数与代码的一致性检查
```

```bash
cd frontend
npm run build          # 生产构建
npm run format:check   # Prettier
npm run verify         # 模板绑定 / 图模型 / 图谱状态与布局 / 组件渲染 / UI 契约 / 对比度守卫
```

> 本仓库没有 CI，以上守卫需在本地显式执行。改动文档中的任何计数后，先运行 `check_docs.py --fix`，再运行测试，不要手工搜索替换。

---

## 部署

原生部署（Windows / Linux，不需要 Docker）见 **[DEPLOY.md](DEPLOY.md)**：环境变量与模型准备、Nginx 反向代理（示例见 [`frontend/nginx.example.conf`](frontend/nginx.example.conf)）、systemd 服务单元、备份清单与故障排查。

---

## 项目结构

```text
ai-library-ollama/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI + lifespan
│   │   ├── config.py            # 配置常量（env-driven）
│   │   ├── lib_data.py          # lib-data/ 目录布局的唯一来源
│   │   ├── database/            # session / models / chroma
│   │   ├── routers/             # 22 个路由模块
│   │   ├── services/            # 39 个服务模块
│   │   ├── prompts/             # 系统提示 + 工具速查 + 人格 + 文档精炼提示
│   │   ├── tools/               # 31 个 LangChain @tool（+ common / registry / arguments）
│   │   ├── schemas/             # 22 个 Pydantic v2 模块
│   │   ├── utils/               # auth / chunker / sse / context / sql / json_extract
│   │   └── cli/support.py       # 脚本共用工具（输出 / 子进程 / 路径 / API 调用）
│   ├── scripts/                 # 数据与运维脚本（见下表）
│   ├── tests/                   # 86 个离线 pytest 模块
│   ├── run.py                   # uvicorn 入口（日志轮转）
│   └── seed_data.py             # 示例馆藏 / 管理员 / 知识条目 / 规章
├── frontend/
│   ├── scripts/                 # 前端守卫（npm run verify）
│   └── src/
│       ├── views/               # 20 个页面
│       ├── components/          # layout / layout-map / chat / common / activities / books / community / knowledge / space / special
│       ├── stores/              # 5 个 Pinia Store
│       ├── api/                 # 23 个 API 模块
│       ├── composables/         # useAsyncGuard / useAutoScroll / useBackgroundTask / useNaiveTheme / useNotice / useSpeech / useThemeMode + special/*
│       ├── utils/               # 纯函数与展示映射（含 chartTheme 图表色板）
│       └── router/              # 路由与守卫
├── lib-data/                    # 图书馆开放数据（gitignored，约 107 MB）
├── start.py                     # 一键启动：环境 → 依赖 → 数据 → 前后端
├── AGENTS.md                    # 开发约束与已知陷阱（唯一事实源）
├── API_STYLE.md                 # HTTP 接口风格：资源/RPC、分页、错误、端点模板
├── DEPLOY.md                    # 部署文档
├── DESIGN.md                    # 设计方案
├── docs/review/                 # 2026-11-06 审查与优化报告（快照，不作为当前事实源）
└── README.md
```

`backend/scripts/` 下的脚本：

| 脚本                         | 作用                                                                  |
| ---------------------------- | --------------------------------------------------------------------- |
| `init_demo.py`               | 演示数据总入口，结束时逐项核对每个功能是否真的有数据                  |
| `seed_data.py`               | 示例馆藏 / 管理员 / 知识条目 / 规章（不需要 Ollama）                  |
| `seed_demo.py`               | 填满各功能的演示数据；`--reset` 只删自己造的行                        |
| `fetch_demo_sources.py`      | 从 Wikidata 抓取闽南语料（需联网，只需跑一次）                        |
| `import_lib_data.py`         | 图书馆开放数据导入 CLI（scholars / books / borrowings / space / all） |
| `migrate_lib_data_layout.py` | 把 `lib-data/` 迁移到 ASCII 布局（默认试运行）                        |
| `verify_demo_seed.py`        | 填充 / 幂等 / 重置的完整循环验证，并比对真实数据是否被改动            |
| `check_docs.py`              | 文档计数与代码的一致性检查                                            |
| `generate_demo_data.py`      | 虚拟读者与行为的生成模块（由 `seed_demo.py` 调用）                    |

更细的说明见 [backend/README.md](backend/README.md)、[frontend/README.md](frontend/README.md) 与 [AGENTS.md](AGENTS.md)。

# Backend — AI 图书馆智能系统

基于 FastAPI + LangGraph ReAct Agent 的智能图书馆后端服务。

## 技术栈

| 层       | 技术                                                                                        |
| -------- | ------------------------------------------------------------------------------------------- |
| 框架     | FastAPI + Uvicorn（入口 `run.py`）                                                          |
| LLM 编排 | LangChain + LangGraph（`langchain.agents.create_agent`）                                    |
| 对话模型 | DeepSeek（`ChatOpenAI` Responses API，默认）或本地 Ollama `ChatOllama`，见 `llm_factory`    |
| 嵌入     | 本地 Ollama `bge-m3`（`OllamaEmbeddings`）                                                  |
| 重排序   | `sentence-transformers` `CrossEncoder`，`BAAI/bge-reranker-v2-m3`                           |
| 向量库   | ChromaDB（**3 个 collection**，本地持久化）                                                 |
| 关系库   | SQLite + SQLAlchemy async（**38 张表**，**仅支持 SQLite**）                                 |
| 认证     | JWT (**HS256**) + bcrypt                                                                    |
| 文档     | pypdf + BeautifulSoup4 + openpyxl（开放数据导入用）                                         |
| 联网搜索 | 可插拔 Provider：博查 / 百度千帆 / SearXNG / DeepSeek Search + Fetch；图片搜索使用百度千帆  |
| 测试工具 | pytest + pytest-asyncio + pytest-xdist（8 进程并行）+ pytest-timeout；ruff（lint + format） |

## 快速启动

虚拟环境位于 **`backend/.venv`**（不在项目根目录）。

```bash
cd backend

python -m venv .venv                                        # 首次创建
.venv/Scripts/python.exe -m pip install -r requirements.txt -c constraints.txt  # Windows
.venv/bin/pip install -r requirements.txt -c constraints.txt                    # Linux/macOS

# 需要跑测试 / lint 时追加开发依赖
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt -r requirements.txt -c constraints.txt

cp .env.example .env        # 编辑并至少填写 DEEPSEEK_API_KEY

.venv/Scripts/python.exe seed_data.py    # 示例数据（无需 Ollama，向量化失败会告警跳过）
.venv/Scripts/python.exe run.py          # http://127.0.0.1:8000
```

Swagger UI：默认关闭；在 `.env` 设 `ENABLE_API_DOCS=true` 并重启后访问 <http://127.0.0.1:8000/docs>。

> **必须用 `.venv/Scripts/python.exe`，不要用 `py` 或裸 `python`。**
> `.venv/pyvenv.cfg` 是 `include-system-site-packages = false`，用系统解释器会直接
> `ModuleNotFoundError: No module named 'dotenv'`。

对话模型默认走 DeepSeek 在线 API。缺少 `DEEPSEEK_API_KEY` 时，第一次对话会**快速失败**并给出配置提示（不会静默回退到 Ollama）；完全离线开发请设 `LLM_PROVIDER=ollama`。

## 项目结构

```
backend/
├── run.py                       # Uvicorn 入口 (127.0.0.1:8000) + 日志轮转
├── seed_data.py                 # 数据库填充脚本
├── pull_models.py               # 拉取 Ollama / HuggingFace 模型
├── scripts/                     # 数据与运维脚本（见下表）
│   ├── init_demo.py             # 演示数据总入口 + 逐项自检
│   ├── seed_demo.py             # 填满各功能的演示数据（含 --reset）
│   ├── fetch_demo_sources.py    # 从 Wikidata 抓取闽南语料（需联网）
│   ├── import_lib_data.py       # 图书馆开放数据导入 CLI（scholars / books / borrowings / space / all）
│   ├── migrate_lib_data_layout.py  # 把 lib-data/ 迁到 ASCII 布局
│   ├── verify_demo_seed.py      # 填充 / 幂等 / 重置 全循环验证
│   ├── generate_demo_data.py    # 虚拟读者生成函数（被 seed_demo 调用，非 CLI）
│   └── check_docs.py            # 文档计数一致性检查
├── requirements.txt             # 直接依赖清单（UTF-8，带下界）
├── constraints.txt             # 已验证的运行时版本约束（含 chromadb 1.5.9）
├── requirements-dev.txt         # ruff + pytest（含 xdist / timeout）
├── pyproject.toml               # 项目元信息 + ruff / pytest 配置
├── .env.example                 # 环境变量示范
├── tests/                       # 离线测试（模块数由 check_docs 统计）
└── app/
    ├── main.py                  # FastAPI app + lifespan + 22 个 router 注册
    ├── config.py                # 全部配置常量（加载 backend/.env）
    ├── database/
    │   ├── models.py            # 38 个 SQLAlchemy ORM 模型（38 张表）
    │   ├── session.py           # 异步引擎（SQLite-only + NullPool + PRAGMA：外键/WAL/temp_store）
    │   └── chroma.py            # ChromaDB 客户端 + 3 个 collection
    ├── routers/                 # 22 个模块，158 个端点
    │   ├── health.py            # 3
    │   ├── auth.py              # 4（登录 / 当前资料 / 更新资料 / 自助改密）
    │   ├── chat.py              # 13（会话 CRUD + 置顶/重命名/批量操作 + SSE 消息流）
    │   ├── books.py             # 6（集合查询 + 检索兼容别名）
    │   ├── catalog.py           # 6（在线 OPAC 检索 / 详情 / 馆藏）
    │   ├── borrowing.py         # 1
    │   ├── regulations.py       # 8（集合查询 + 检索兼容别名）
    │   ├── knowledge.py         # 11（CRUD + PDF/微信导入 + 索引）
    │   ├── memory.py            # 12（画像/反馈/自定义记忆/阅读偏好/重置/按借阅重建）
    │   ├── persona.py           # 2（虚拟馆员人格 + 我的阶段）
    │   ├── community.py         # 5（兴趣图谱 + 学习社群）
    │   ├── space.py             # 8（空间使用分析）
    │   ├── layout.py            # 3（馆藏布局：示意平面 / 目录优先定位 / 分类册数）
    │   ├── analysis.py          # 4（AI 解读：空间解读 + 个人画像）
    │   ├── special_collection.py# 26（特藏 CRUD/检索 + 知识图谱 + 虚拟策展）
    │   ├── insights.py          # 5（馆藏分析）
    │   ├── activities.py        # 10（活动中心：目录 / 草稿 / 发布 / 公众号导入与同步）
    │   ├── latest_news.py       # 5（最新消息：官网三栏目同步 + AI 审核）
    │   ├── reading.py           # 1（官网阅读活动档案）
    │   ├── sync_admin.py        # 3（同步管理：配置 / 仪表盘 / 触发）
    │   ├── speech.py            # 2（语音能力探测 + 整段 ASR；TTS 走 WebSocket）
    │   └── admin.py             # 20（统计 + 图书/用户/借阅/索引/任务管理）
    ├── services/                # 39 个服务
    │   ├── llm_factory.py       # 按 LLM_PROVIDER 构建对话模型 + LLMService 单例
    │   ├── agent_service.py     # AgentService：按人格编译 agent 图 + 流式事件 + 读者画像
    │   ├── embedding_service.py # OllamaEmbeddings 单例
    │   ├── rag_service.py       # 嵌入 / 多集合检索 / 重排 / 向量替换与删除
    │   ├── reranker_service.py  # CrossEncoder 后台加载 + 有界等待 + 冷却
    │   ├── document_service.py  # PDF 提取 / 微信抓取（含验证页拦截）/ 精炼 / 分块
    │   ├── checkpoint_service.py# AsyncSqliteSaver 生命周期（SQLite-only）
    │   ├── task_tracker.py       # 后台协程登记与关停（服务不反向依赖 app.main）
    │   ├── memory_store.py      # 长期记忆（LangGraph BaseStore + 偏好标签聚合）
    │   ├── recommendation_feedback_service.py  # 推荐反馈与 RecommendationRecord 匹配
    │   ├── catalog_service.py   # OPAC 检索 / 详情 / 馆藏解析（统一错误）
    │   ├── catalog_fields.py    # OPAC 字段与排序映射
    │   ├── catalog_models.py     # OPAC 领域模型（schemas/catalog.py 只 re-export）
    │   ├── catalog_highlight_service.py  # 热门榜 / 官网书单同步与快照
    │   ├── official_content_service.py   # 官网服务指南 / 读者规章 / 阅读活动档案同步
    │   ├── sync_admin_service.py # 同步配置落库 / 运行记录 / 触发 / 仪表盘聚合
    │   ├── lifecycle_service.py # 全生命周期阶段推导（8 阶段）
    │   ├── interest_graph_service.py  # 兴趣向量 / 余弦相似度 / 社群聚类 / 图谱
    │   ├── promotion_service.py # 阅读推广生成（基于真实馆藏接地）
    │   ├── special_collection_service.py  # 门面：实现在 special_collection/
    │   ├── special_collection/  # 索引 / 图谱 / 策展 / 学人画像
    │   ├── collection_insight_service.py  # 馆藏分析（全部 SQL 聚合）
    │   ├── analysis_service.py     # AI 解读层（事实确定、AI 只写解读 + 缓存 + 回填校验）
    │   ├── reader_profile_service.py  # 个人阅读画像的事实构建（仅本人数据）
    │   ├── space_service.py       # 门面：实现在 space/
    │   ├── space/                 # 座位/研讨室/门禁导入 + 备考统计 + 空间洞察
    │   ├── activity_service.py    # 门面：实现在 activity/
    │   ├── activity/              # 规则抽取 / 查询 / 公众号同步 / AI 整理
    │   ├── layout_service.py      # 馆藏布局：目录馆藏地优先 → 楼层/书架图元；索书号分类号兜底（读 v5.1 JSON）
    │   ├── lib_data_service.py  # 开放数据：学者库解析 + 确定性三元组生成
    │   ├── lib_book_service.py  # 开放数据：馆藏目录导入 + 借阅需求洞察
    │   ├── speech/             # 语音：引擎解析 / 整段 ASR / TTS WebSocket 桥接
    │   │   ├── engines.py      # 按 SPEECH_PROVIDER 与 Key 解析 tts/asr 引擎
    │   │   ├── asr.py          # 音频形状校验（WAV / Ogg Opus）+ 代理转写
    │   │   └── tts.py          # 计费字符与字节限界 / 鉴权 / 并发占位 / 双向转发
    │   ├── search/              # 联网搜索 Provider + DeepSeek Fetch
    │   │   ├── base.py          # SearchProvider 抽象
    │   │   ├── bocha.py         # 博查搜索（默认）
    │   │   ├── baidu.py         # 百度千帆 AI 搜索
    │   │   ├── searxng.py       # SearXNG
    │   │   ├── deepseek.py      # DeepSeek Search / Fetch
    │   │   └── factory.py       # 按 SEARCH_PROVIDER 选择
    │   └── deepseek/            # DeepSeek 协议细节：端点 / 思考 / 文件 / OCR
    │       ├── endpoints.py     # base_url 归一与各端点路径
    │       ├── chat_model.py    # Responses API 扩展参数
    │       ├── reasoning.py     # reasoning_text 流式补丁
    │       ├── safety.py        # 内容安全审核参数与拒答文本
    │       ├── blocks.py        # 消息内容块读取
    │       ├── server_web_tools.py  # 服务端联网工具声明与引用提取
    │       ├── files.py         # Files API 上传 / 删除（附件 deepseek 轨）
    │       └── ocr.py           # OCR 按页识别（知识库 PDF 导入）
    ├── prompts/                 # 模型提示词集中在这里（成块正文在 .md，短模板在 .py 常量）
    │   ├── __init__.py          # 对话/文档提示的再导出
    │   ├── loader.py            # .md 提示词读取与 {{NAME}} 占位符渲染
    │   ├── chat_prompt.py       # 系统提示 + 跨工具路由（chat/*.md）
    │   ├── persona.py           # 3 套虚拟馆员人格（personas/*.md，身份/语气/风格/语气示例）
    │   ├── context_blocks.py    # 每轮注入的上下文块与字面标记
    │   ├── document_prompt.py   # 文档整理 / 拆条 / 活动整理（document/*.md）
    │   ├── analysis_prompt.py   # AI 解读与阅读画像（内联常量 + f-string 小模板）
    │   ├── promotion_prompt.py  # 阅读推广（内联常量）
    │   ├── special_prompt.py    # 特藏三元组抽取与 AI 策展（special/*.md）
    │   ├── news_prompt.py       # 最新消息审核（内联常量）
    │   └── title_prompt.py      # 会话标题（内联 f-string 模板）
    ├── tools/                   # 31 个 LangChain @tool（+ common/registry/arguments）
    │   ├── README.md            # 工具清单大纲（分组与职责索引；契约见各 @tool docstring）
    │   ├── registry.py          # ToolRegistry（注册 31 个工具）
    │   ├── arguments.py         # 工具入参清理与限界
    │   ├── common.py            # 图书工具的公共分发、编号匹配与架位格式化
    │   ├── utility.py     # get_current_datetime
    │   ├── ask_user.py          # ask_user（需求确认表单，return_direct）
    │   ├── book_search.py       # search_books（含索书号/记录号）
    │   ├── book_detail.py       # get_book_detail（支持 marc_no）
    │   ├── book_location.py     # get_book_location（编号优先，书名回退）
    │   ├── book_recommend.py    # recommend_books（含类别别名映射）
    │   ├── book_descriptions.py # online 模式下四个图书工具的描述
    │   ├── book_highlights.py  # get_book_highlights（含 new_books）
    │   ├── reader.py      # 读者借阅、阅读画像、学习伙伴与社群
    │   ├── knowledge_search.py  # search_knowledge_base（query + scope）
    │   ├── memory.py      # remember_user_preference / log_recommendation_feedback
    │   ├── online_search.py     # search_web
    │   ├── reading_activities.py# list_reading_activities
    │   ├── web_fetch.py         # fetch_web_page
    │   ├── reading_promotion.py # generate_reading_promotion
    │   ├── special_collection.py  # 特藏检索、详情、学人档案与展览
    │   ├── collection_management.py  # get_collection_insights
    │   ├── space_usage.py       # get_space_utilization
    │   ├── activity.py          # list_activities / get_activity_detail
    │   └── latest_news.py       # search_latest_news / get_latest_news_detail
    ├── schemas/                 # 22 个 Pydantic v2 模块
    ├── lib_data.py              # lib-data/ 目录布局的唯一来源
    ├── cli/support.py           # 脚本共用工具（输出 / 子进程 / 路径 / API 调用）
    └── utils/
        ├── auth.py              # JWT/bcrypt + get_current_user/get_optional_user/require_admin
        ├── chunker.py           # RecursiveCharacterTextSplitter（中文优化）
        ├── context.py           # ContextVar：当前用户 ID + SourcesCollector + CardCollector
        ├── sql.py               # SQL LIKE 转义
        └── sse.py               # SSE 事件格式化
```

## 数据库模型

### SQLite 表（38 张）

**核心业务**

| 表                         | 主要字段                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `users`                    | id, username, password_hash, full_name, role, department, major, grade, preferences(JSON)                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `locations`                | id, floor, section, shelf, description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `books`                    | id, **marc_no**(唯一), **call_no**(索引), title, author, isbn, publisher, category, description, location_id(FK), status                                                                                                                                                                                                                                                                                                                                                                                                |
| `regulations`              | id, title, content, category, effective_date, is_vectorized, source_url（官网原文；手工条目的依据）                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `knowledge_entries`        | id, title, content, category, source, status, vectorization_version, is_vectorized                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `chat_sessions`            | id(UUID), user_id(FK), title, created_at, updated_at, **pinned**。列表按 `pinned desc, updated_at desc` 排序；重命名/置顶不会改写 `updated_at`                                                                                                                                                                                                                                                                                                                                                                          |
| `chat_messages`            | id, session_id(FK), role, content, **tool_steps(JSON)**, **process_steps(JSON)**, **sources(JSON)**, **cards(JSON)**, **server_tool_items(JSON)**, **attachments(JSON)**, attachment_name, **reasoning**, reasoning_seconds, created_at。`process_steps` 保存思考与工具的真实交错顺序；`server_tool_items` 存服务端联网工具的原始 item（含 `signature`），只用于下一轮原样回传上游，绝不下发前端；旧的 `tools_used` / `retrieved_docs` 已从模型移除（只写不读，且塞的是给模型的原始检索内容），存量库里可能仍残留这两列 |
| `chat_attachments`         | id, owner, session_id(FK), message_id(FK), filename, mime, size, kind(image/document/text), storage_key, sha256, text, file_id, file_expires_at, created_at。原件在 `ATTACHMENT_STORAGE_DIR`，游客附件只存进程内存；`file_id` 是 deepseek 轨的 Files API 引用，本地轨为空                                                                                                                                                                                                                                               |
| `borrowing_records`        | id, user_id(FK), book_id(FK), borrowed_at, returned_at, due_date, status                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `user_preference_tags`     | id, user_id(FK), tag, weight, source                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `recommendation_records`   | id, user_id(FK), query_context, keywords_used(JSON), recommended_books(JSON), accepted                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `user_memory_entries`      | id, user_id(FK), namespace, key, value(JSON)，唯一约束 (user_id, namespace, key)                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `user_memory_items`        | id, user_id(FK), kind(fact/preference/goal/dislike), title, content, tags(JSON), pinned, active, source, created_at, updated_at；读者自己维护的长期记忆                                                                                                                                                                                                                                                                                                                                                                 |
| `user_reading_preferences` | id, user_id(FK, 唯一), favorite_categories(JSON), favorite_authors(JSON), formats(JSON), languages(JSON), notes, updated_at；显式阅读偏好                                                                                                                                                                                                                                                                                                                                                                               |
| `catalog_highlights`       | id, source(opac/library), kind, scope, rank, marc_no, title, author, publisher, call_no, cover_url, source_url, metric_name, metric_value, item_type, extra(JSON), synced_at                                                                                                                                                                                                                                                                                                                                            |
| `catalog_highlight_syncs`  | id, source, kind, status, item_count, error, synced_at，唯一约束 (source, kind)                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `sync_settings`            | id, task(唯一), enabled, interval_hours, months, updated_by, updated_at                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `sync_runs`                | id, task(索引), trigger, status(索引), started_at(索引), finished_at, summary(JSON), error；索引 (task, started_at)                                                                                                                                                                                                                                                                                                                                                                                                     |

**特藏数字人文**

| 表                         | 主要字段                                                                                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `special_collection_items` | id, title, collection_type(minnan/hongshu/language/other), creator, era, language, carrier, description, content, source_url(外部键), keywords(JSON), is_vectorized |
| `knowledge_triples`        | id, item_id(FK), subject, predicate, object, subject_type, object_type, confidence, **source_span**（原文依据）                                                     |
| `exhibitions`              | id, title, subtitle, period, curator, theme, narrative, stops/sections(JSON), tags, graph_nodes, layout, sources, provider, created_by(FK)                          |
| `exhibition_stops`         | id, exhibition_id(FK), item_id(FK), order_index, title, caption                                                                                                     |

**阅读推广 / 官网内容 / 社群 / 馆藏洞察**

| 表                    | 主要字段                                                                                                |
| --------------------- | ------------------------------------------------------------------------------------------------------- |
| `reading_promotions`  | id, kind(review/recommendation/activity), book_title, title, content, provider, created_by(FK)          |
| `reading_articles`    | id, project_key(索引), project_label, title, summary, published_at(索引), source_url(唯一), is_external |
| `community_groups`    | id, name, theme, keywords(JSON), member_count                                                           |
| `community_members`   | id, group_id(FK), user_id(FK), affinity，唯一约束 (group_id, user_id)                                   |
| `collection_insights` | id, kind(purchase/idle/duplicate/category_gap/borrowed_hot), severity, title, detail, evidence(JSON)    |

- `DATABASE_URL` 必须是 `sqlite+aiosqlite://...`，其他取值在导入时直接抛错（设计如此，避免静默降级）。
- 默认库文件：`backend/data/db/library.db`；连接池为 `NullPool`，connect 事件里逐个连接设置：
  `foreign_keys=ON`、`temp_store=MEMORY`、`busy_timeout=15000`、`journal_mode=WAL`、`synchronous=NORMAL`。
  详见下文「SQLite 注意事项」。

### 数据目录（`backend/data/`）

根目录只放子目录，运行期文件按用途归档：

| 路径                            | 用途                                            |
| ------------------------------- | ----------------------------------------------- |
| `db/library.db`                 | 主数据库                                        |
| `checkpoints/checkpoints.db`    | LangGraph 会话检查点                            |
| `runtime/background_tasks.json` | 后台任务快照                                    |
| `runtime/.secret_key`           | 未设置 `SECRET_KEY` 时自动生成的 JWT 密钥       |
| `seed/`                         | `demo_seed.json` / `demo_sources.json` 演示语料 |
| `reports/`                      | 官网与运行时报告快照                            |
| `baselines/`                    | 注释 / AST / 提示词 A/B 基线                    |
| `scratch/`                      | 一次性分析脚本与产物                            |
| `attachments/`、`web_images/`   | 对话附件原件与网页图片缓存                      |
| `chroma_db/`、`hf_cache/`       | 向量库与模型缓存                                |
| `backups/`                      | 数据库备份                                      |

旧布局用 `scripts/normalize_data_dir.py --apply` 迁移；脚本幂等，目标存在时只跳过、不覆盖。

### ChromaDB 集合（3 个）

`knowledge_entries`、`regulations`、**`special_collections`**，
持久化目录 `backend/data/chroma_db`。

特藏单独一个集合是有意的：特藏检索不应被通用 FAQ 文本稀释。

> `book_info` 与 `faq` 曾经也在 `COLLECTIONS` 里，但始终没有任何写入方或读取方
> （实测向量数为 0），已作为废弃设计删除。不要再加回来。

## API 端点

共 **158 个端点，分布在 22 个 router** 中。接口风格、分页与异步任务约定见根目录
[`API_STYLE.md`](../API_STYLE.md)。

### Health（3）

| 方法 | 路径                   | 认证 | 说明                                                               |
| ---- | ---------------------- | ---- | ------------------------------------------------------------------ |
| GET  | `/api/v1/health`       | 否   | 轻量存活检查（兼容旧探活）                                         |
| GET  | `/api/v1/health/live`  | 否   | 进程存活，不触依赖                                                 |
| GET  | `/api/v1/health/ready` | 否   | 逐项检查 DB/Chroma/嵌入；外部依赖失败标 degraded，核心失败返回 503 |

### Auth（4）

| 方法  | 路径                    | 认证 | 说明                                          |
| ----- | ----------------------- | ---- | --------------------------------------------- |
| POST  | `/api/v1/auth/login`    | 否   | 登录；`multipart/form-data`，返回 JWT + user  |
| GET   | `/api/v1/auth/me`       | 是   | 当前用户资料（显示名/院系/专业/年级）         |
| PATCH | `/api/v1/auth/me`       | 是   | 更新当前用户资料；只接受上述四个字段，写审计  |
| POST  | `/api/v1/auth/password` | 是   | 自助改密；校验旧密码并使全部已签发 token 失效 |

### Chat（13）

| 方法   | 路径                                          | 认证         | 说明                             |
| ------ | --------------------------------------------- | ------------ | -------------------------------- |
| GET    | `/api/v1/chat/capabilities`                   | 否           | 思考 / 图片 / 附件上限           |
| POST   | `/api/v1/chat/sessions`                       | 是           | 创建会话                         |
| GET    | `/api/v1/chat/sessions`                       | 是           | 列出用户会话（置顶优先）         |
| PATCH  | `/api/v1/chat/sessions/{session_id}`          | 是           | 重命名 / 置顶；不改变 updated_at |
| POST   | `/api/v1/chat/sessions/batch-pin`             | 是           | 批量置顶 / 取消置顶              |
| POST   | `/api/v1/chat/sessions/batch-delete`          | 是           | 批量删除本人会话                 |
| DELETE | `/api/v1/chat/sessions/{session_id}`          | 是           | 删除会话                         |
| DELETE | `/api/v1/chat/sessions`                       | 是           | 删除全部会话                     |
| POST   | `/api/v1/chat/attachments`                    | 可选（游客） | 上传附件（图片/文档）            |
| GET    | `/api/v1/chat/attachments/{attachment_id}`    | 是           | 下载本人上传的原件               |
| GET    | `/api/v1/chat/web-images/{image_id}`          | 否           | 读取网页图片缓存（内容哈希地址） |
| POST   | `/api/v1/chat/messages`                       | 可选（游客） | 发送消息（SSE 流）               |
| GET    | `/api/v1/chat/sessions/{session_id}/messages` | 是           | 获取历史消息                     |

`session_id` 必须匹配 `^[A-Za-z0-9_-]{8,64}$`；游客还必须带 `guest-` 前缀。

`POST /chat/messages` 另有三个提问选项：`deep_think`（本轮启用思考模式，命中另一张
编译好的图）、`web_search`（本轮允许联网搜索）、`attachment_ids`（本轮随消息发送的
附件 id 列表，最多 `MAX_ATTACHMENTS_PER_MESSAGE` 个）。图片以 base64 原生内容块发送；
文档默认把抽取出的正文注入上下文，`ATTACHMENT_PARSER=deepseek` 时改为先上传 Files API、
用 `input_file` 块透传（失败回退正文）。附件抽取、原件存储与归属校验见
`app/services/attachment_service.py`，标题生成见 `app/services/chat_title_service.py`。
LangGraph 的 thread id 会按主体命名空间隔离（`guest:<sid>` / `user:<id>:<sid>`）。

### Books（6）

| 方法 | 路径                               | 认证         | 说明                                                 |
| ---- | ---------------------------------- | ------------ | ---------------------------------------------------- |
| GET  | `/api/v1/books`                    | 可选（游客） | 书目集合查询（REST 风格；分页/过滤为查询参数）       |
| GET  | `/api/v1/books/search`             | 可选（游客） | 检索兼容别名（书名/作者/ISBN/**索书号**/**记录号**） |
| GET  | `/api/v1/books/categories`         | 可选（游客） | 分类统计（搜索首页快捷入口用）                       |
| GET  | `/api/v1/books/stats`              | 可选（游客） | 全馆册数与已分类册数（馆藏总数唯一口径）             |
| GET  | `/api/v1/books/{book_id}`          | 可选（游客） | 图书详情（含 `call_no` 与 `shelf_address`）          |
| GET  | `/api/v1/books/{book_id}/location` | 可选（游客） | 图书位置（无独立架位记录时回退为索书号排架）         |

### Catalog（6）

`BOOK_DATA_SOURCE=online` 时前端改用这组端点；`db` 模式下检索/详情/馆藏返回 409，
`config` 仍可读取，用于前端判断当前模式。

| 方法 | 路径                                       | 认证         | 说明                                             |
| ---- | ------------------------------------------ | ------------ | ------------------------------------------------ |
| GET  | `/api/v1/catalog`                          | 可选（游客） | OPAC 集合查询（REST 风格；分页/过滤为查询参数）  |
| GET  | `/api/v1/catalog/config`                   | 否           | 数据源、检索字段、能力开关与提示                 |
| GET  | `/api/v1/catalog/search`                   | 可选（游客） | 实时 OPAC 检索兼容别名                           |
| GET  | `/api/v1/catalog/books/{marc_no}`          | 可选（游客） | OPAC 书目详情 + 馆藏摘要                         |
| GET  | `/api/v1/catalog/books/{marc_no}/holdings` | 可选（游客） | 复本馆藏地、架位与状态                           |
| GET  | `/api/v1/catalog/highlights`               | 否           | OPAC 热门榜与官网书单快照（`limit` 每组上限 20） |

### Borrowing（1）

| 方法 | 路径                   | 认证 | 说明         |
| ---- | ---------------------- | ---- | ------------ |
| GET  | `/api/v1/borrowing/my` | 是   | 我的借阅记录 |

### Regulations（8）

| 方法   | 路径                                          | 认证         | Admin | 说明                      |
| ------ | --------------------------------------------- | ------------ | ----- | ------------------------- |
| GET    | `/api/v1/regulations`                         | 可选（游客） | —     | 规章集合查询（REST 风格） |
| GET    | `/api/v1/regulations/search`                  | 可选（游客） | —     | 搜索规章兼容别名          |
| GET    | `/api/v1/regulations/{regulation_id}`         | 可选（游客） | —     | 规章详情                  |
| POST   | `/api/v1/regulations`                         | 是           | 是    | 创建规章                  |
| PUT    | `/api/v1/regulations/{regulation_id}`         | 是           | 是    | 更新规章                  |
| DELETE | `/api/v1/regulations/{regulation_id}`         | 是           | 是    | 删除规章                  |
| POST   | `/api/v1/regulations/{regulation_id}/reindex` | 是           | 是    | 重建向量索引              |
| POST   | `/api/v1/regulations/reindex-all`             | 是           | 是    | 全部重建索引              |

> 规章分类只有借阅规则 / 行为规范 / 服务指南。存量 `hours` / `membership` 在启动迁移中
> 归入 `service`；前端筛选与表单不再提供「开放时间」「会员制度」。

### Knowledge（11）

| 方法   | 路径                                             | 认证 | Admin | 说明                           |
| ------ | ------------------------------------------------ | ---- | ----- | ------------------------------ |
| GET    | `/api/v1/knowledge`                              | 是   | 是    | 列出条目（分页/筛选）          |
| GET    | `/api/v1/knowledge/stats`                        | 是   | 是    | 条目数 / 索引覆盖 / 分类数总览 |
| GET    | `/api/v1/knowledge/{entry_id}`                   | 是   | 是    | 单条条目详情                   |
| POST   | `/api/v1/knowledge`                              | 是   | 是    | 创建条目                       |
| PUT    | `/api/v1/knowledge/{entry_id}`                   | 是   | 是    | 更新条目                       |
| DELETE | `/api/v1/knowledge/{entry_id}`                   | 是   | 是    | 删除条目                       |
| POST   | `/api/v1/knowledge/upload-pdf`                   | 是   | 是    | 上传 PDF                       |
| GET    | `/api/v1/knowledge/upload-pdf/{entry_id}/status` | 是   | 是    | 查询 PDF 处理状态（前端轮询）  |
| POST   | `/api/v1/knowledge/import-wechat`                | 是   | 是    | 导入微信文章                   |
| POST   | `/api/v1/knowledge/{entry_id}/reindex`           | 是   | 是    | 重建索引                       |
| POST   | `/api/v1/knowledge/reindex-all`                  | 是   | 是    | 全部重建索引                   |

> 知识条目的分类固定为「通用资料 / 常见问题 / 图书馆公告 / 规章制度」，来源固定为「手动录入 / PDF 文档导入 / 公众号文章导入 / 图书馆官网」；库里存的就是界面显示的中文，前端不再做二次映射。创建、更新与 PDF 上传都会归一化，未知值返回 422；历史英文代码与 `feq` 拼写由启动迁移转换。前端选项的唯一来源是 `frontend/src/utils/knowledgeMeta.js`。

> `GET /api/v1/knowledge` 与 `GET /api/v1/knowledge/{entry_id}` **需要管理员**
> （`require_admin`）：知识库正文与板块仅管理员可直接查看，所有用户（含游客）
> 只能通过智能助手检索获取内容。

PDF 导入的文本提取有两条轨道，由 `KNOWLEDGE_OCR_PROVIDER` 选择：默认 `local` 用 pypdf；
`deepseek` 在流水线步骤 1 调 `app/services/deepseek/ocr.py`（`POST {base}/v1/tools/ocr`，
按页识别并剥离坐标标记），`OcrError` 只记 warning 并回退 pypdf，回合照常完成。OCR 与
`refine` 无关地总会执行，所以付费轨无论是否勾选整理都计一次 `ADMIN_AI_LIMIT`；
判定条件 `_ocr_track_enabled()` 由配额计数与步骤 1 共用。

### Memory（12）

| 方法   | 路径                                     | 认证 | 说明                                          |
| ------ | ---------------------------------------- | ---- | --------------------------------------------- |
| GET    | `/api/v1/memory/profile`                 | 是   | 用户完整画像（含资料可见性）                  |
| PATCH  | `/api/v1/memory/profile/visibility`      | 是   | 更新本人资料可见性与院系/专业展示开关         |
| GET    | `/api/v1/memory/items`                   | 是   | 自定义记忆列表（可按 kind/active 过滤）       |
| POST   | `/api/v1/memory/items`                   | 是   | 新建自定义记忆                                |
| PATCH  | `/api/v1/memory/items/{item_id}`         | 是   | 更新本人记忆；非本人按 404                    |
| DELETE | `/api/v1/memory/items/{item_id}`         | 是   | 删除本人记忆                                  |
| GET    | `/api/v1/memory/preferences`             | 是   | 显式阅读偏好                                  |
| PUT    | `/api/v1/memory/preferences`             | 是   | 整体替换阅读偏好                              |
| DELETE | `/api/v1/memory/recommendations`         | 是   | 清除本人推荐记录                              |
| POST   | `/api/v1/memory/recommendation/feedback` | 是   | 推荐反馈                                      |
| POST   | `/api/v1/memory/rebuild`                 | 是   | 按借阅重建偏好标签（只替换 `borrowing` 来源） |
| DELETE | `/api/v1/memory/reset`                   | 是   | 重置长期记忆（含自定义记忆与阅读偏好）        |

### Persona（2）

| 方法 | 路径                        | 认证 | 说明                             |
| ---- | --------------------------- | ---- | -------------------------------- |
| GET  | `/api/v1/persona`           | 否   | 人格列表（形象/场景/多模态能力） |
| GET  | `/api/v1/persona/lifecycle` | 可选 | 当前读者的服务阶段与推导来源     |

### Community（5）

| 方法 | 路径                            | 认证 | Admin | 说明                                     |
| ---- | ------------------------------- | ---- | ----- | ---------------------------------------- |
| GET  | `/api/v1/community/me`          | 是   | —     | 学习伙伴撮合 + 我的社群                  |
| GET  | `/api/v1/community/communities` | 是   | —     | 全部兴趣社群                             |
| GET  | `/api/v1/community/graph`       | 是   | 是    | 兴趣图谱（含全员院系与标签，故限管理员） |
| POST | `/api/v1/community/recompute`   | 是   | 是    | 后台重新聚类并落库（202 + task_id）      |
| GET  | `/api/v1/community/readers`     | 是   | —     | 读者画像（非管理员只看 public 资料）     |

> 兴趣画像与社群结果走 5 分钟进程内快照（`SNAPSHOT_TTL_SECONDS`），`/me`、`/communities`、
> `/readers` 与 `/graph` 共用同一份；`POST /community/recompute` 强制刷新并落库。

> 没有「单个读者画像」端点：`readers` 已经把全部画像一次算出来（`build_profiles`），
> 取其中一条只是多一次全量计算，没有任何额外信息。

> `/readers` 当前无前端调用点：页面上的读者列表由 `/community/graph` 的节点派生
> （`InterestGraphPanel`）。端点保留；若要下线，先同步本表与 `check_docs.py`。

### Special Collections（26）

| 方法   | 路径                                                             | 认证 | Admin | 说明                                            |
| ------ | ---------------------------------------------------------------- | ---- | ----- | ----------------------------------------------- |
| GET    | `/api/v1/special-collections/types`                              | 否   | —     | 特藏类别字典                                    |
| GET    | `/api/v1/special-collections/search`                             | 可选 | —     | 结构化检索（题名/责任者/年代）                  |
| GET    | `/api/v1/special-collections/semantic`                           | 可选 | —     | 语义检索（特藏集合内）                          |
| GET    | `/api/v1/special-collections/graph`                              | 可选 | —     | 图谱邻接数据（`subject` / `keyword` 聚焦）      |
| GET    | `/api/v1/special-collections/graph/entities`                     | 可选 | —     | 实体候选（聚焦输入框提示）                      |
| GET    | `/api/v1/special-collections/graph/aliases`                      | 是   | 是    | 实体别名列表                                    |
| POST   | `/api/v1/special-collections/graph/aliases`                      | 是   | 是    | 登记实体别名                                    |
| DELETE | `/api/v1/special-collections/graph/aliases/{alias_id}`           | 是   | 是    | 删除实体别名                                    |
| GET    | `/api/v1/special-collections/graph/stats`                        | 可选 | —     | 图谱统计（含关键词分布与归档数）                |
| GET    | `/api/v1/special-collections/exhibitions`                        | 可选 | —     | 展线列表（公开端只返回已发布）                  |
| GET    | `/api/v1/special-collections/exhibitions/{exhibition_id}`        | 可选 | —     | 展线详情（按章节与动线返回）                    |
| POST   | `/api/v1/special-collections/exhibitions`                        | 是   | 是    | 生成策展草稿（策展主题 + 说明）                 |
| PUT    | `/api/v1/special-collections/exhibitions/{exhibition_id}`        | 是   | 是    | 更新策展元数据与展项                            |
| PATCH  | `/api/v1/special-collections/exhibitions/{exhibition_id}/status` | 是   | 是    | 发布 / 转草稿 / 归档                            |
| DELETE | `/api/v1/special-collections/exhibitions/{exhibition_id}`        | 是   | 是    | 删除展线（级联展项）                            |
| POST   | `/api/v1/special-collections`                                    | 是   | 是    | 录入特藏                                        |
| POST   | `/api/v1/special-collections/import`                             | 是   | 是    | 从公众号/正文导入特藏（能力已有，暂无管理页面） |
| PUT    | `/api/v1/special-collections/{item_id}`                          | 是   | 是    | 更新特藏                                        |
| PATCH  | `/api/v1/special-collections/{item_id}/status`                   | 是   | 是    | 归档 / 恢复特藏（保留正文、关系与向量）         |
| DELETE | `/api/v1/special-collections/{item_id}`                          | 是   | 是    | 删除特藏（向量先删）                            |
| GET    | `/api/v1/special-collections/{item_id}`                          | 可选 | —     | 特藏详情                                        |
| GET    | `/api/v1/special-collections/{item_id}/triples`                  | 可选 | —     | 该特藏的三元组                                  |
| GET    | `/api/v1/special-collections/{item_id}/profile`                  | 可选 | —     | 学人档案（红树学者：论文与合作关系）            |
| POST   | `/api/v1/special-collections/{item_id}/extract`                  | 是   | 是    | 后台重抽该特藏关系（202 + task_id）             |
| POST   | `/api/v1/special-collections/reindex`                            | 是   | 是    | 后台批量建立特藏向量索引（202 + task_id）       |
| POST   | `/api/v1/special-collections/graph/rebuild`                      | 是   | 是    | 后台批量重建图谱（202 + task_id）               |

### Insights（5）

| 方法 | 路径                                   | 认证 | Admin | 说明                           |
| ---- | -------------------------------------- | ---- | ----- | ------------------------------ |
| GET  | `/api/v1/insights/collection`          | 是   | 是    | 馆藏分析报告，只读最近一次快照 |
| GET  | `/api/v1/insights/collection/overview` | 是   | 是    | 馆藏与流通总量（只读标量聚合） |
| GET  | `/api/v1/insights/collection/summary`  | 是   | 是    | 快照分类计数                   |
| POST | `/api/v1/insights/collection/refresh`  | 是   | 是    | 显式重新分析                   |
| GET  | `/api/v1/insights/thresholds`          | 是   | 是    | 当前判定阈值（让结论可复核）   |

> GET 只读快照；需要重新分析时调用显式 POST `/collection/refresh`。
> 报告同时返回 `kinds`（类别标签 / 归属 / 描述 / 空态 / 重算提示）与口径说明；
> `/thresholds` 返回可直接渲染的 `fields`。前端不再维护第二份类别文案。

### Space（8）

| 方法 | 路径                        | 认证 | Admin | 说明                                        |
| ---- | --------------------------- | ---- | ----- | ------------------------------------------- |
| GET  | `/api/v1/space/overview`    | 是   | —     | 数据集规模 + 洞察数                         |
| GET  | `/api/v1/space/insights`    | 是   | —     | 空间洞察，只读最近快照（无快照时返回空）    |
| POST | `/api/v1/space/refresh`     | 是   | 是    | 显式重算                                    |
| GET  | `/api/v1/space/seats`       | 是   | —     | 座位分布：区域 / 楼层 / 时段 / 状态         |
| GET  | `/api/v1/space/rooms`       | 是   | —     | 研讨室预约量与平均到组人数                  |
| GET  | `/api/v1/space/gate`        | 是   | —     | 门禁人流：小时 / 通道 / 院系 + 到馆频次结构 |
| GET  | `/api/v1/space/readers/top` | 是   | —     | 院系到馆总量（**院系级**汇总，非个人排行）  |
| GET  | `/api/v1/space/thresholds`  | 是   | —     | 判定阈值，便于复核                          |

> 返回体**只含聚合值**：`/seats` 与 `/gate` 的响应里不会出现任何 `student_id` / `reader_id`。

### Layout（3）

| 方法 | 路径                    | 认证 | Admin | 说明                                     |
| ---- | ----------------------- | ---- | ----- | ---------------------------------------- |
| GET  | `/api/v1/layout/floors` | 否   | —     | 四层直角化书架色块 + 分区图元 + 版本说明 |
| GET  | `/api/v1/layout/locate` | 否   | —     | 索书号/馆藏地 → 楼层 / 分区 / 目录架号   |
| GET  | `/api/v1/layout/stats`  | 否   | —     | 各学科区在馆册数（首次计算后缓存）       |

> 布局数据来自 `resources/library_layout.json`（v5.1 直角化手动描点模型）。  
> 所有轮廓、图元与中庭吸附到 1px 正交网格；中庭统一为 72×106 的居中矩形，  
> `openAreas` 是叠加边界而非楼板孔洞。当前只含 v5 主色块与中庭，没有卫生间、  
> 楼梯、房间号等设施点。接口不会返回书架级 XY；多书架段通过 `feature_ids` /  
> `anchors` 返回，空分组保留在数据中但不进入图例。`/locate` 的 `shelf_number`  
> 会按 `features[].shelfStart` / `shelfEnd` 选中具体书架段；例如 46–60 段只返回  
> 该 feature。定位结果的 `status` / `instruction` 必须如实展示目录、分类兜底或  
> “仅到楼层”的精度。三个端点均公开。

### Activities（10）

| 方法   | 路径                                      | 认证 | Admin | 说明                                      |
| ------ | ----------------------------------------- | ---- | ----- | ----------------------------------------- |
| GET    | `/api/v1/activities`                      | 是   | —     | 活动目录（默认只返回 `published`）        |
| GET    | `/api/v1/activities/{activity_id}`        | 是   | —     | 活动详情（未发布对非管理员返回 404）      |
| GET    | `/api/v1/activities/wechat-status`        | 是   | 是    | 公众号 Provider 配置状态                  |
| POST   | `/api/v1/activities`                      | 是   | 是    | 新建活动                                  |
| PUT    | `/api/v1/activities/{activity_id}`        | 是   | 是    | 更新活动                                  |
| DELETE | `/api/v1/activities/{activity_id}`        | 是   | 是    | 删除活动                                  |
| POST   | `/api/v1/activities/import-urls`          | 是   | 是    | 后台批量导入（默认入草稿，202 + task_id） |
| POST   | `/api/v1/activities/sync-wechat`          | 是   | 是    | 公众号 API 同步（未配置凭据返回 503）     |
| POST   | `/api/v1/activities/refine-batch`         | 是   | 是    | 后台批量 AI 整理（202 + task_id）         |
| POST   | `/api/v1/activities/{activity_id}/refine` | 是   | 是    | 单条 AI 整理                              |

> 抓取内容默认入草稿，**绝不泄露给学生**：列表默认只返回已发布，单条读取对非管理员返回 404（不是 403，避免泄露资源存在），`include_unpublished` 与 `status` 对非管理员都不生效（统一强制为已发布）。活动状态为 published / draft / cancelled，列表不提供 `status` 查询参数；最新消息的审核状态筛选见上一节。

### Latest News（5）

| 方法 | 路径                               | 认证         | Admin | 说明                                                          |
| ---- | ---------------------------------- | ------------ | ----- | ------------------------------------------------------------- |
| GET  | `/api/v1/latest-news`              | 可选（游客） | —     | 最新消息列表（默认只返回已发布）                              |
| GET  | `/api/v1/latest-news/{news_id}`    | 可选（游客） | —     | 消息详情（未发布对非管理员返回 404）                          |
| GET  | `/api/v1/latest-news/admin/status` | 是           | 是    | 同步运行状态与统计                                            |
| POST | `/api/v1/latest-news/sync`         | 是           | 是    | 管理员手动触发同步（202 + task_id，轮询 `/admin/tasks/{id}`） |
| PUT  | `/api/v1/latest-news/{news_id}`    | 是           | 是    | 编辑 / 发布 / 撤下                                            |

> 来源是官网三个栏目（新闻 / 通知公告 / 讲座预告），存入 `latest_news`，`hourly_sync_loop` 按落库配置的间隔自动同步。新消息先为 `pending`，AI 只判断是否适合公开、不改写事实；仅已发布记录进入公开 API 与 `search_latest_news`。

### Reading Activities（1）

| 方法 | 路径                         | 认证 | 说明                                       |
| ---- | ---------------------------- | ---- | ------------------------------------------ |
| GET  | `/api/v1/reading-activities` | 否   | 官网阅读活动档案（专题筛选 / 搜索 / 分页） |

> `ONLINE_DATA_MODE=off` 时返回 `enabled=false` 与空列表；on 模式下按专题与关键词查询 `reading_articles`。
> 这里返回的是文章档案，`published_at` 只是文章发布日期，不代表活动开始时间；活动时间与报名以原文为准。
> 列表只返回标题、摘要、专题、日期与外链，正文留在官网。
> 前端已并入活动中心的「阅读活动档案」视图（`/activities?tab=reading`，旧地址 `/reading-activities` 重定向），本 API 不变。

### Analysis（4）

| 方法 | 路径                      | 认证 | Admin | 说明                                     |
| ---- | ------------------------- | ---- | ----- | ---------------------------------------- |
| GET  | `/api/v1/analysis/space`  | 是   | 是    | 读取上次生成的空间 AI 解读（未生成 404） |
| POST | `/api/v1/analysis/space`  | 是   | 是    | 生成/刷新空间解读                        |
| GET  | `/api/v1/analysis/reader` | 是   | —     | 读取**本人**的阅读画像                   |
| POST | `/api/v1/analysis/reader` | 是   | —     | 生成/刷新**本人**的阅读画像              |

> 生成走 `POST` 而不是 `GET`：一次调用 3–10 秒且真实计费，不能随页面加载自动触发。
> `reader` 的 `user_id` 一律取自 token，**接口不接受该参数** —— 否则任何人都能读别人的画像。

### Admin（20）

| 方法   | 路径                                           | 说明                                    |
| ------ | ---------------------------------------------- | --------------------------------------- |
| GET    | `/api/v1/admin/stats`                          | 系统统计                                |
| GET    | `/api/v1/admin/indexes/status`                 | 三类索引状态、孤儿向量与最近任务        |
| POST   | `/api/v1/admin/indexes/{collection}/rebuild`   | 逐条安全重建指定集合（后台任务）        |
| POST   | `/api/v1/admin/indexes/rebuild-all`            | 先清空目标集合再重建（后台任务）        |
| GET    | `/api/v1/admin/indexes/jobs/{job_id}`          | 轮询索引任务进度                        |
| POST   | `/api/v1/admin/indexes/clean-orphans`          | 清理数据库已不存在条目的向量            |
| GET    | `/api/v1/admin/locations`                      | 馆藏位置选项（图书编辑表单）            |
| GET    | `/api/v1/admin/books`                          | 图书列表（`q` 支持书名/作者/编号检索）  |
| POST   | `/api/v1/admin/books`                          | 新增图书                                |
| PUT    | `/api/v1/admin/books/{book_id}`                | 更新图书                                |
| DELETE | `/api/v1/admin/books/{book_id}`                | 删除图书（有借阅记录时 409）            |
| GET    | `/api/v1/admin/users`                          | 用户列表                                |
| POST   | `/api/v1/admin/users`                          | 新增用户                                |
| PUT    | `/api/v1/admin/users/{user_id}`                | 更新用户                                |
| POST   | `/api/v1/admin/users/{user_id}/reset-password` | 重置用户密码                            |
| GET    | `/api/v1/admin/borrowing`                      | 借阅记录列表                            |
| POST   | `/api/v1/admin/borrowing/{record_id}/return`   | 归还登记（同时释放 `Book.status`）      |
| POST   | `/api/v1/admin/catalog/highlights/refresh`     | 立即刷新热门榜与官网书单快照            |
| GET    | `/api/v1/admin/tasks`                          | 最近长任务列表（`active=1` 只看运行中） |
| GET    | `/api/v1/admin/tasks/{task_id}`                | 轮询长任务状态、结果与失败原因          |

Admin 路由的全部端点都需要 `require_admin`（`user.role == "admin"`）。

### Sync Admin（3）

| 方法 | 路径                            | 认证 | Admin | 说明                                                                                     |
| ---- | ------------------------------- | ---- | ----- | ---------------------------------------------------------------------------------------- |
| GET  | `/api/v1/admin/sync`            | 是   | 是    | 同步任务配置、最近运行、内容规模与公众号状态                                             |
| PUT  | `/api/v1/admin/sync/settings`   | 是   | 是    | 保存任务开关、间隔与阅读回溯月数                                                         |
| POST | `/api/v1/admin/sync/{task}/run` | 是   | 是    | 后台触发一次同步（`latest_news` / `catalog_highlights` / `official_content` / `wechat`） |

> 配置写入 `sync_settings`，优先于环境变量；保存后下一轮循环或进程重启生效。
> 运行记录中最新消息沿用 `latest_news_sync_runs`，其余任务写入 `sync_runs`。
> `ONLINE_DATA_MODE=off` 时触发返回 409；同一任务运行中重复触发也返回 409。
> 手动触发立即返回 202，进度由 `GET /api/v1/admin/sync` 轮询。

### Speech（2 + 1 WebSocket）

| 方法 | 路径                          | 认证 | 说明                                                                        |
| ---- | ----------------------------- | ---- | --------------------------------------------------------------------------- |
| GET  | `/api/v1/speech/capabilities` | 否   | 返回 `{tts, asr}` 引擎（`deepseek` / `browser` / `none`），前端据此显示入口 |
| POST | `/api/v1/speech/asr`          | 可选 | 整段转写：形状校验 → 代理 DeepSeek ASR；形状不合规 422，上游不可用 503      |
| WS   | `/api/v1/speech/tts`          | 可选 | TTS 流式桥接；不在 OpenAPI 里，协议见 `app/services/speech/tts.py`          |

引擎解析只在 `app/services/speech/engines.py::resolve_speech_engines()`：`SPEECH_PROVIDER=auto`
时有 `DEEPSEEK_API_KEY` 用 `deepseek`、否则 `browser`；`deepseek` 缺 Key 时两端返回 `none`。

ASR 只接受 16 位 PCM WAV 或 Ogg Opus，上限 8 MiB、时长上限 120 秒（WAV 按头时长，Ogg 按末页
granule 位置换算，解析不出有效 granule 时只按体积放行）；`duration_ms` 非整数时
归一为 0。TTS 桥接的客户端帧依次为 `{"type":"start","token"?,"voice_id"?}`、
若干 `{"event":"text","text"}` 与 `{"event":"finish_text"}`，服务端回二进制 24 kHz 16 位
单声道 PCM，收尾发 `{"event":"finish"}` 或 `{"event":"error","message"}`。

TTS 限界：单连接累计 10000 计费字符（汉字算 2、其余算 1）与 64 KiB 文本、首帧等待 10 秒、
文本帧空闲 60 秒、每主体并发 1 路（登录按账号、游客按 IP）。上游 `Authorization` 由后端添加，
出站连接 `proxy=None`；音色白名单只有 `stella` / `tide`。ASR 与 TTS 共用 `SPEECH_LIMIT`
限流桶（默认 10 分钟 30 次），与对话、AI 解读、管理端三组桶独立。

## 服务层

### AgentService（`app/services/agent_service.py`）

`AgentService` 是唯一的 Agent 执行入口，用 `langchain.agents.create_agent` 组装：

```
chat model (llm_factory) + ToolRegistry.get_all()
  + build_persona_block(persona) + CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE
  ├── checkpointer: CheckpointService.get_saver() → AsyncSqliteSaver
  └── store:        LibraryMemoryStore
```

- **按人格编译多张图**（`_agents` 以人格 key 为索引），共享模型/工具/checkpointer/store。
  人格影响身份与语气，因此属于 system prompt，而不是每轮向模型解释一遍。
  人格块**前置**，使基础提示词的溯源与引用规则在冲突时仍然优先。
- `_get_agent(persona)` 懒加载 + 双重检查加锁；`asyncio.Lock` 在类定义时直接构造
  （Python 3.10+ 的 asyncio 原语在首次使用时才绑定事件循环，无需懒创建）。
- `run_stream()` 产出规范化事件：`metadata`、`token`、`tool_call`、`tool_result`、`error`、`done`，
  整体包在 `asyncio.timeout(120)` 内，避免 Provider 挂起长期占用请求。
  `metadata` 是保留帧：仅回执服务端 `session_id`，没有第二段载荷，前端
  （`api/chat.js` 的 `HANDLERS`）不注册处理器。
- `_build_user_context()` 仅在命中推荐/偏好类关键词时拼接读者画像
  （`[读者画像 — 用于个性化推荐]` + `[用户当前问题]`），普通检索类问题不注入，以保持提示精简。
- **生命周期块每轮都注入**（不同于读者画像）：新生的服务重点对普通提问同样适用。

### RAG 引用溯源（`sources` 事件）

工具通常向模型返回文本；`fetch_web_page` 还可以返回多模态图片内容块，但结构化引用
没有别的通道交回 HTTP 处理器。因此：

1. 路由在 `POST /chat/messages` 中创建一个请求级 `SourcesCollector`，放入 `app/utils/context.py` 的 ContextVar；
2. `search_knowledge_base` / `search_special_collections` / `search_latest_news` 检索后调用
   `collector.add(...)`；`search_web` / `fetch_web_page` 也会把网络结果以
   `collection="web"` 加入，`source_url` 用于前端直接打开外链；同一 URL 由收集器去重；
   **`add()` 返回的全局编号必须写回工具返回给模型的文本**（`[参考 N]`），
   否则模型在正文里无号可标，来源面板有内容而答案里没有角标；
3. 路由在每次 `tool_result` 后、来源数量变化时提前发一次 SSE `sources` 帧，收尾再发最终一次；
   这样最终回答流式期间 `citationCount` 已经有值，`[参考 N]` 能即时渲染成角标；
   只等收尾发会让前端在整个流式期间把角标剥掉，回答结束后才突然出现；
4. 引用同时写入 `chat_messages.sources`（JSON 列），`MessageResponse.sources` 让历史消息无需重放 SSE 也能展示。
   前端把馆内资料与网络来源分组展示，网络项带虚线边框、「外链」徽章，并在新标签页打开。

为什么跨任务可见：ContextVar 在子任务中是**拷贝**，但拷贝共享同一对象引用，因此在 Agent 任务内修改这个**可变对象**，对创建它的处理器可见（重新赋值 ContextVar 本身则不会回传）。`current_user_id` 依赖的是同一机制的反方向。

**失败路径也会发 `sources`**：早期版本只在流正常结束时发出，导致「检索成功但回答失败」时引用被丢弃。

### 结构化书目卡片（`cards` 事件）

`recommend_books`、`search_books` 与 `get_book_location` 除了返回给模型的文本，还会通过
`app/tools/common.py::publish_books_card()` 把书目与馆藏位置写入请求级
`app/utils/context.py::CardCollector`。字段全部来自本地数据库或 OPAC，模型不参与填写。

1. 同一 `(kind, mode)` 的多次工具调用合并成一张卡片，按书目编号或题名去重；
2. 路由在流结束、`done` 之前发出 SSE `cards` 帧，失败路径同样发；
3. 卡片同时写入 `chat_messages.cards`，`MessageResponse.cards` 让历史消息无需重放 SSE；
4. 收口时按正文 `《…》` 引用顺序把推荐候选前置；只改顺序，字段仍来自工具。
   卡片带可选的 `featured_count`，表示命中了多少本正文引用，供前端决定提示文案；
5. 前端 `BookResultCards.vue` 按 `mode` 渲染“候选书目 / 检索结果 / 馆藏位置”，
   推荐与检索用横向书架、一屏 2 本，支持左右拖动/滑动，标题右侧箭头也可点击翻页；卡片内固定书名两行、
   作者行、出版社行、横线、索书号行，保证字段对齐；馆藏位置保留单列。推荐反馈固定在
   卡片底部操作行（桌面与触屏一致），检索结果与馆藏
   位置不显示反馈；没有 `cards` 的旧消息退回正文书名解析。
6. 在线检索列表不返回复本；对可见的 `source=opac` 条目，前端按 `marc_no`
   请求 `/api/v1/catalog/books/{marc_no}/holdings`，显示“馆藏 N / 无馆藏 / 馆藏未知”。
   横向书架只预取首屏两张，其余滚动到附近再查；不要为了卡片在检索/推荐工具里逐条
   抓取馆藏，那会把一次检索变成 N 次外部请求。

网页图片卡片是另一种 `cards` 分组：`fetch_web_page` 从公开页面提取图片，
`search_web_images` 通过百度千帆图片模态按主题检索图片；两者经
`web_image_service` 做 SSRF、类型与大小校验后落到 `WEB_IMAGE_CACHE_DIR`，再发布
`{kind: "web_images", mode: "page|search", items: [...]}`。重复网页的图片会追加到同一卡片，
工具完成时通过 SSE 提前发送，卡片只保存同源缓存路径与来源页，
不保存远程 URL 或 base64；`GET /api/v1/chat/web-images/{image_id}` 按内容哈希读取。
没有被持久化聊天卡片引用的缓存图片在 TTL 后回收；仍被会话历史引用的图片保留，避免刷新后出现失效图。
同一轮内，符合条件的少量图片还会作为多模态内容块随工具输出交给模型；工具摘要只
取文本块，不能把 base64 带进 `tool_steps` 或 SSE。

在线荐书使用 `sort_field="cata_date"` 并排除期刊/报纸。OPAC 的“相关度”对宽泛中文词
排序很差（“计算机”首页是 2001 年的图书馆学报告与期刊），不能用于荐书；`search_books`
仍按用户检索意图使用相关度。

书目卡片只覆盖书目类工具；FAQ、规章与纯文本回答保持 Markdown，不把全部工具结果卡片化。

### 交互表单卡片

`ask_user` 用于需求存在真实歧义、必须由读者在有限选项中决定的场景。工具参数由
Pydantic 校验：最多 3 个问题、每题 2–6 个选项，标题与选项都有长度上限；通过
`CardCollector.publish("form", "ask", ...)` 发布，字段由工具生成，模型不能直接拼 HTML。

`ask_user` 使用 `return_direct=True`：工具执行后直接结束本轮图，不允许模型在读者未
选择前继续猜测。路由仍按正常回合收口标题与卡片，表单轮允许没有正文；`form` 卡片随
`chat_messages.cards` 落库，刷新后由前端回放。

前端提交时按 `submit_subject` 与固定字段模板把答案组织成“我的……需求”普通用户消息，再调用现有 `sendMessage()`；
只有最新一条助手消息上的表单可操作，后续出现用户消息后自动禁用，不新增恢复端点。

### 图书馆流程卡

`get_library_workflow` 展示由应用维护的找书流程节点，避免依赖模型生成 Mermaid 才能显示核心办理路径；检索步骤可进入馆藏检索。开放式流程仍由 `MarkdownContent` 渲染 Mermaid。

### 最终回答流式与思考计时

最终回答不再整段缓存到 `on_chat_model_end`。`AgentService.run_stream()` 为每个
model run 维护独立状态：正文分片先经过约 150ms 门控，确认没有工具信号后立即下发；
出现 `tool_call_chunks` / `invalid_tool_calls` 时把该 run 标记为工具轮并丢弃正文。
若正文已经显示后才暴露工具调用，服务端发 `token_reset`，路由与前端按 `keep_chars`
截断；最终 `full_response` 只由没有工具调用的 run 贡献。这样首字延迟是 provider
首 token 时间，而不是整段生成时间；断连时已下发的 token 也能按半截回答保存。

思考时长在每个 run 内分别计时：从该 run 首个思考分片到首个回答 token（或工具信号），
`reasoning_done` 事件回传累计秒数。注意它是 service→route 的内部事件，**不发给前端**；
客户端的权威值是 `done.reasoning_seconds`。不能从本轮首个思考一直算到
最终模型结束，否则工具执行与回答生成都会被误算进“已思考 N 秒”。

### 对话模型工厂（`app/services/llm_factory.py`）

按 `LLM_PROVIDER` 选择：

| 取值               | 实现                                                     | 说明                                    |
| ------------------ | -------------------------------------------------------- | --------------------------------------- |
| `deepseek`（默认） | `DeepSeekChatOpenAI`（继承 `ChatOpenAI`，Responses API） | 需要 `DEEPSEEK_API_KEY`，缺失时报错退出 |
| `ollama`           | `langchain_ollama.ChatOllama`                            | 本地离线开发，使用 `OLLAMA_CHAT_MODEL`  |

DeepSeek 走 `use_responses_api=True`；图片、思考与工具调用都在 Responses 请求里编码。
`app/services/deepseek/reasoning.py` 只补一条上游未映射的事件：`response.reasoning_text.delta`
→ `reasoning` 块的 `reasoning_text` 子块（`summary` 恒空）。
`LLMService` 是进程级单例，首次使用时构建。

`DEEPSEEK_THINKING` 默认 `enabled`，只决定前端是否显示开关；每轮默认仍传
`reasoning_effort="none"`，用户手动开启时才使用 `DEEPSEEK_REASONING_EFFORT`
（`low` / `high` / `max`，默认 `high`）。思考时**不传** `temperature`，延迟与成本上升。
`agent_service._extract_reasoning()` 负责取思考内容，`_extract_text()` 只取回答，两条通道不能合并。

联网有两条实现，由 `DEEPSEEK_WEB_SEARCH_MODE` 切换：`api`（默认，`search/deepseek_search.py`
直连 `/v1/tools/search`、`/v1/tools/fetch`）与 `server`（`deepseek_web_search` /
`deepseek_read_url` 由服务端执行，引用以 `url_citation` 返回）。`server` 模式要求
`LLM_PROVIDER=deepseek` 且 `ONLINE_DATA_MODE=on`，并自动摘掉本地 `search_web` / `fetch_web_page`。
带客户端 function 工具时，服务端只允许在思考模式下使用这两个工具或 `safety_check=high`，
因此 `AgentService.effective_thinking()` 会强制思考；用户未开深度思考时不展示思考过程。
`DEEPSEEK_SAFETY_CHECK`（`off` / `low` / `high`）控制内容安全审核；开启后拒答会由
`REFUSAL_ANSWER` 替换已下发的正文。

### 附件双轨与知识库 OCR

`attachment_service.ensure_deepseek_files()` 在 `POST /chat/messages` 装载附件、完成会话
存在性校验之后运行：
`ATTACHMENT_PARSER=deepseek`（且 `LLM_PROVIDER=deepseek`，否则 config 告警并降级 `local`）
时，登录用户的文档附件在首次发送时惰性上传 Files API（`deepseek/files.py`，`purpose` 与
`expires_after` 必须先于 `file`，30 天有效期），`file_id` / `file_expires_at` 落
`chat_attachments`。未过期即复用，距过期不足 1 小时或过期时间未知时重传；上传失败留空
`file_id`，该轮按本地抽取文本回答，回合不失败。`agent_service._build_human_content()` 把
有 `file_id` 的文档编成 `{"type":"input_file","file_id":…}` 块（LangChain 原生透传，无需
补丁），此时不再注入本地文本块，避免同一份正文出现两遍。游客、图片与纯文本附件不上传。
删除会话在数据库提交后 best-effort `DELETE {base}/files/{file_id}`。

知识库 PDF 的 OCR 轨见 API 端点的「Knowledge」一节，实现是 `deepseek/ocr.py::recognize_document()`：
按页拼接 `pages[].text`、剥离 `<｜box｜>` 与 `<｜ref｜>` 标记，`finish_reason=length` 的页只记
warning 后照常拼接。两类调用（Files 与 OCR）的失败都折算成中文可读错误，不含异常类型、
Key 或文件路径。

### 会话检查点（`checkpoint_service.py`）

`AsyncSqliteSaver` 持久化到 `backend/data/checkpoints/checkpoints.db`，仅此一种实现。
每轮对话结束（**包括失败与游客路径**）由 `AgentService.clear_session_state()` 清理 ——
早期版本只在成功路径清理，失败后下一轮会把同一段历史重复追加。

### 长期记忆（`LibraryMemoryStore`）

实现 LangGraph `BaseStore`，落在 `user_memory_entries` 表。Namespace 约定：

```
("users", "{id}", "profile")     → 用户画像摘要
("users", "{id}", "preferences") → 偏好标签（从 user_preference_tags 聚合，带权重）
("users", "{id}", "borrowing")   → 借阅历史摘要
("users", "{id}", "interests")   → 从对话中提取的兴趣
("users", "{id}", "context")     → 用户持久化上下文
```

`remember_user_preference` 与 `log_recommendation_feedback` 两个工具**在工具内部直接落库**。
`DELETE /api/v1/memory/recommendations` 只删除当前用户的 `recommendation_records`，
不删除偏好标签、记忆条目或对话历史；学生与管理员都只能清自己的记录。

`user_memory_items` 是读者自己维护的记忆条目，`user_reading_preferences` 是显式阅读偏好。
`get_user_profile_text()` 只注入 `active=True` 的记忆（置顶优先，最多 8 条、每条截断）
与阅读偏好；`DELETE /memory/reset` 会连同这两张表一起清空。自定义记忆的 CRUD 一律按
`user_id` 过滤，非本人条目按 404 处理。

### RAG 流程

```
入库：文档 → RecursiveCharacterTextSplitter(500/100) → bge-m3 嵌入 → ChromaDB
查询：query → bge-m3 嵌入（一次）→ ChromaDB 检索（top_k=10）→ CrossEncoder 重排（top 5）→ LLM 上下文
```

`RAGService.retrieve_multi()` 先嵌入一次、再在所有目标 collection 上检索并统一重排。
ChromaDB 是同步 API，调用方需通过 `asyncio.to_thread()` 执行。

**索引入口只有一个：`RAGService.replace_entry_vectors()`。** 它**先算嵌入、再删旧向量**，
因此嵌入失败不会把已索引的条目从检索中抹掉。早期版本是「先删后嵌 + 吞掉异常」，
结果是接口返回 200、`is_vectorized=True`，而向量实际为 0 —— 静默的索引丢失。

### 特藏数字人文（`special_collection_service.py`）

- **索引**：写入独立 collection `special_collections`，元数据前缀题名/责任者/年代/载体，
  使「红树学人 手稿」这类查询即使正文不重复这些词也能命中。
- **知识图谱**：`extract_triples_for_item()` 用 LLM 从**非结构化正文**抽取关系，
  要求 `evidence` 必须是原文逐字片段（可溯源，也让幻觉关系暴露）；
  重新抽取是**替换**该 item 的全部三元组，避免重复运行累积近似重复。
- **实体对齐**（`graph_alignment.py`）：名称先做 NFKC、空白折叠、去末尾敬称与常用简繁转换，
  再按 `knowledge_entity_aliases` 表映射人工别名。只做**读时对齐**，不改写 40 万条已入库三元组。
  节点 id 是 `{kind}:{规范名}`；同一实体只保留一个节点，类型按全库出现过的类型取最具体者。
- **关系融合**：`load_graph(fuse=True)` 把同一 `(源, 谓词, 目标)` 的多条边合并为一条，
  带回 `item_ids` / `evidences` / `count`。全球疾病负担类论文的
  `论文—刊载于→LANCET` 会重复数百次，不融合时画布上是一叠完全重合的边。
  自环（`subject == object`，如把论文题名误填成期刊名）不进入图谱，统计与实体候选
  同样排除；`focus.edge_count` 才是画布上的关系数，`focus.triple_count` 是原始行数。
- **跨资料聚焦**：`GET /graph?subject=陈嘉庚` 返回 `focus`，包含命中的所有资料、
  关键词、类别与别名；`GET /graph?keyword=…` 对非实体关键词返回关键词节点及其命中的
  资料主体，即使没有任何三元组也会返回关键词节点（不会显示「无关键词」）。
  关键词与活跃实体同名时改按实体自我网络返回（`focus.type=entity`），前端把筛选与
  URL 切到 `subject`，不再保留只含命中资料三元组的子图；否则同一个词点开会得到
  规模完全不同的两张图。
- **虚拟策展**：`generate_exhibition()` 先按「显式 item_ids → 中文/英文主题词匹配 →
  语义检索 → 补齐」挑选候选，再把策展主题与说明一起交给模型；输出包含章节、标签、
  关联图谱节点与版式说明。只允许引用候选清单内的 `item_id`，虚构条目会被丢弃；
  生成结果先入 `draft`，管理员发布后才对外可见。
- **学人档案清理**：`scripts/clean_scholar_archive.py` 默认 dry-run，按
  `resources/scholar_cleanup_rules.json` 裁剪主题论文、归档低相关学人；写库前生成独立
  SQLite 备份，`--rollback` 可逐列恢复。归档条目不参与检索、图谱与策展，但行与三元组保留。
- **列表接口默认不返回全文**：`GET /search` 的 `include_content` 默认为 false，卡片只取
  著录信息与提要；详情抽屉按 id 再取完整 `content`。学者正文最长约 2.6 万字，列表里
  一次返回 12 条会把首屏变成一次论文库传输。需要导出/管理时显式传 `include_content=true`。

**空间维度**

| 表                        | 主要字段                                                                                           |
| ------------------------- | -------------------------------------------------------------------------------------------------- |
| `seat_reservations`       | id, student_id, floor, area, seat_no, reserve_date, time_slot, status, reserved_at, checkin_out_at |
| `study_room_reservations` | id, term, account, members, member_count, room, time_slot, reserve_date                            |
| `gate_accesses`           | id, reader_id, gender, accessed_at, gate, department                                               |
| `gate_visit_counts`       | id, reader_id, department, visit_count                                                             |
| `space_insights`          | id, kind, severity, title, detail, evidence(JSON)                                                  |

> **这五张表里的 `student_id` / `reader_id` 只用于去重与计数**，是匿名化占位标识，
> 不代表真实身份。空间数据是分布级的，因此本模块**不产出任何面向个人的结论**。

### AI 解读层（`analysis_service.py`）

**事实由确定性计算产出，AI 只写解读。** 数字永远来自 SQL 聚合，大模型不生成数字，
只把算准的数据讲成人话 —— 幻觉没有藏身之处。

- `fingerprint(facts)` —— 输入事实的 sha256，作为缓存键的一部分。数据变了指纹就变，
  旧解读自动失效。**事实载荷里绝不能放时间戳**：那会让指纹每次都变、缓存永不命中，
  每次打开画像都在花钱调 LLM（这个 bug 真实发生过）。
- `verify_citations(text, facts)` —— 绊线，不是证明。它无法区分「模型正确推算的百分比」
  与「编造」，所以 `reader_profile_service._derived` 与空间事实会**预先把常见百分比算好**，
  让这个列表保持信号。`collect_numbers` 会把 0.9592 也登记为 95.92%，避免格式差异误报。
- `analyze(...)` —— 命中缓存直接返回；未命中才 `asyncio.to_thread(build_analysis, ...)`。

### 空间维度（`space_service.py`）

四份空间类数据集的解析与**分布级**分析。导入用 `--dataset space`（整表替换，幂等）。

七类洞察：`peak_hours`（入馆高峰）、`area_imbalance`（区域失衡）、`slot_demand`（时段需求）、
`timeout_rate`（超时与爽约）、`room_utilization`（研讨室利用）、`gate_flow`（到馆频次结构）、
`exam_prep`（备考专区依据）。

**全部用 SQL 聚合**，结果集恒定小（楼层 ≤5、时段 ≤3、院系 ≤30、小时 =24）。
绝不要把 165,656 行门禁记录读进 Python —— 馆藏分析已经因此出过事故。

两个判定上的坑：

- **峰值必须相对于最忙的时段判定，不能用全天固定百分比。** 曾经用「单小时占全天 ≥12%」，
  而实测最高峰 18:00 的 19,380 次只占 11.70%，**没有任何小时达标，整条高峰洞察被静默丢弃**。
- **量级过小的区域不能按「冷门」解读。** 西区只有 56 条预约（占 0.11%），
  说成「北区是西区的 413 倍」算术正确却会误导改造决策 —— 它大概率根本不是自习区。

### 馆藏分析（`collection_insight_service.py`）

四类洞察：`purchase`（高需求低供给）、`idle`（长期零借阅）、`duplicate`（同书名多记录）、
`category_gap`（借阅占比 / 馆藏占比 达到倍率阈值）。

**全部用 SQL 聚合实现**，每个查询的结果集都是常数级（分类数 ≤ 30、候选书 ≤ 20）。
早期版本把整张 `books` 表读进 Python 再做分析 —— 在 22 行时没问题，导入 45 万册后
变成实例化 45 万个 ORM 对象（约 3 GB 内存、十余分钟未结束），期间**长时间持有事务锁死数据库**，
连登录（`SELECT users`）都返回 `database is locked`。这段历史是当前
`temp_store=MEMORY` + WAL + 「GET 不隐式写库」三项设计的由来。

**归属划分**：本服务只拥有 `purchase` / `idle` / `duplicate`，
`category_gap` / `borrowed_hot` 归开放数据导入（有 36,908 条真实借阅）。
重算只替换自己拥有的类型，否则会把真实缺口覆盖成基于 7 条种子借阅的无意义结果
（曾产生过 48512× 这种算术正确但毫无意义的倍率）。

## 工具列表（31 个）

| #   | 名称                            | 说明                                                           | 类型           |
| --- | ------------------------------- | -------------------------------------------------------------- | -------------- |
| 1   | `get_current_datetime`          | 当前日期时间（北京时间）                                       | sync           |
| 2   | `search_books`                  | 图书检索（书名/作者/ISBN/**索书号**/**记录号**）               | async          |
| 3   | `get_book_detail`               | 图书详情（含同类推荐）                                         | async          |
| 4   | `get_book_location`             | 图书物理位置（编号优先，书名回退并说明）                       | async          |
| 5   | `recommend_books`               | 馆藏推荐（类别/关键词）                                        | async          |
| 6   | `search_knowledge_base`         | RAG 检索；`query` + `scope`（`all`/`regulations`/`knowledge`） | sync（线程池） |
| 7   | `search_web`                    | 联网搜索（可插拔 Provider）                                    | async          |
| 8   | `fetch_web_page`                | 读取网页 Markdown 正文（DeepSeek Fetch）                       | async          |
| 9   | `remember_user_preference`      | 记录偏好到长期记忆（工具内落库）                               | async          |
| 10  | `log_recommendation_feedback`   | 记录推荐反馈（工具内落库）                                     | async          |
| 11  | `generate_reading_promotion`    | 生成书评 / 荐书文案 / 读书会策划（**基于真实馆藏接地**）       | async          |
| 12  | `search_special_collections`    | 特藏检索（只搜特藏，与通用知识库分开）                         | async          |
| 13  | `get_collection_insights`       | 馆藏分析（采购建议 / 盘点结论）                                | async          |
| 14  | `get_space_utilization`         | 空间使用（高峰/区域/时段/研讨室）                              | async          |
| 15  | `list_activities`               | 查询已发布的图书馆活动                                         | async          |
| 16  | `search_latest_news`            | 检索已审核发布的官网资讯、通知与讲座                           | async          |
| 17  | `get_book_highlights`           | 热门榜、馆员推荐与新书快报（读取同步快照）                     | async          |
| 18  | `list_reading_activities`       | 按专题检索官网阅读活动档案                                     | async          |
| 19  | `get_my_borrowing`              | 当前读者的借阅记录、应还日期与状态                             | async          |
| 20  | `get_my_reading_profile`        | 当前读者的确定性阅读画像                                       | async          |
| 21  | `find_reading_peers`            | 兴趣相近的学习伙伴撮合                                         | async          |
| 22  | `list_reading_communities`      | 阅读兴趣社群与可见成员                                         | async          |
| 23  | `get_activity_detail`           | 已发布活动的详情与报名信息                                     | async          |
| 24  | `get_latest_news_detail`        | 已发布官网消息全文                                             | async          |
| 25  | `get_special_collection_detail` | 未归档特藏的著录与正文                                         | async          |
| 26  | `get_scholar_profile`           | 红树学人的论文、机构与同机构学者                               | async          |
| 27  | `list_special_exhibitions`      | 已发布的特藏数字展览                                           | async          |
| 28  | `get_special_exhibition_detail` | 已发布特藏展览的叙事、章节与展项                               | async          |
| 29  | `ask_user`                      | 需求歧义时展示选择表单并生成提交消息                           | async          |
| 30  | `search_web_images`             | 百度千帆图片搜索与来源卡片（需启用联网）                       | async          |
| 31  | `get_library_workflow`          | 展示可操作的找书流程卡                                         | async          |

- `BOOK_DATA_SOURCE=online` 时，前四个图书工具改为实时查询 OPAC；工具名不变，
  模型看到的描述由 `book_descriptions.py` 动态替换。在线模式不返回本地借阅状态，
  `marc_no` 与 `call_no` 仍可作为精确检索入口。
- `search_knowledge_base` 用 `scope="all"`（默认）只嵌入一次即可同时检索规章制度与知识库，避免两次 RAG 往返。
- 工具在 `ToolRegistry.initialize_defaults()` 中注册。新增/删除工具需要同步三处：`registry.py`、
  `app/prompts/chat_prompt.py` 的 `TOOL_GUIDANCE`（含「场景 → 工具速查」表）、前端
  `src/utils/toolMeta.js` 的 `TOOL_META`。
  `tests/test_feedback_and_registry.py` 会断言工具集合以防漂移，**并断言每个已注册工具都出现在 `TOOL_GUIDANCE`
  的速查表中**（模型没被告知的工具永远不会被调用）。

#### 提示词与工具描述规范

- 成块的角色/任务提示词放 `app/prompts/` 下的 .md（chat / document / special / analysis /
  news / promotion / personas），目录约定见 `app/prompts/README.md`；
  Python 模块经 `prompts/loader.py` 读取注入，占位符用 `{{NAME}}` 字面替换；细碎的短模板
  （解读、消息审核、标题、推广）内联在各自 .py 的三引号常量里，含 JSON 示例的正文
  不用 f-string 承载（大括号会出问题）。
- 长提示词统一按“角色、任务、输入与信任边界、规则、输出契约、失败行为”组织；任务提示可以增加示例，但不得省略失败行为。
- `@tool` docstring 固定为五段：`工具作用`、`使用条件`、`参数与可选`、`返回值`、`失败与边界`。
  工具名一律动词开头，参数名与返回字段必须与实现一致。工具清单大纲见 `app/tools/README.md`。
- 工具入参统一经 `app/tools/arguments.py` 的 `clean_text()` 与 `clamp_int()` 清理与限界；错误文本不得包含异常类型、SQL、路径或配置项。
- 工具重命名保留历史消息兼容：`get_popular_books` → `get_book_highlights`、`special_collection_search` → `search_special_collections`、`collection_insights` → `get_collection_insights`、`space_utilization` → `get_space_utilization`、`search_books_online` → `search_web`。
  前端 `src/utils/toolMeta.js` 的 `LEGACY_TOOL_ALIASES` 负责旧消息的展示映射。

### 联网搜索与网页抓取

- `SEARCH_PROVIDER` 选择搜索后端。`deepseek` 走 DeepSeek 官方 Search API；
  `DEEPSEEK_SEARCH_NEED_CONTENT=1` 时搜索结果直接带正文，默认关闭，改用 `fetch_web_page` 按需抓取。
- Search 请求带 `ori_question`：`search_web` 把本轮用户原始问题传给 Provider
  （取自 chat 路由写入的 `current_question` ContextVar，取不到时退回检索词）；
  Provider 在 `ori_question` 归一化为空时省略该键，其余 Provider 忽略该参数。
- Search 响应映射 `site_name` / `site_icon` / `rerank_score` / `authority` 到 `SearchResult`；
  `authority` 以 `-1` 表示未知，非字符串与非数值字段降级为默认值。排序维持 API 返回顺序，
  不在客户端按 `rerank_score` 重排。`site_icon` 随 `sources` 帧下发，来源面板有图标时显示站点图标。
- `fetch_web_page` 走 DeepSeek 官方 Fetch API；正文按 `DEEPSEEK_FETCH_MAX_CHARS` 截断，
  `DEEPSEEK_FETCH_ENABLED=0` 可关闭该工具。
- 两者复用 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL`，可用 `DEEPSEEK_SEARCH_API_KEY` /
  `DEEPSEEK_SEARCH_BASE_URL` 覆盖；Search 与 Fetch 分别按成功请求计费，账号级 QPS 各 5。
- 畸形但 HTTP 200 的响应降级为空结果 / 空页面；HTTP 错误会带上 Provider 的 `error.message`
  与状态码，工具返回可读文本而不是抛异常。

## 开放数据导入

大赛附件提供 9 份数据集（约 410 万行）。CLI：`scripts/import_lib_data.py`。

```bash
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run   # 只报告不写库
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars             # 学者库 → 特藏 + 图谱
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset books                # 馆藏目录（45 万册）
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset borrowings           # 需求侧洞察
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset all
```

**已导入规模**：10,417 位学人 + 约 40 万条关系、453,255 册馆藏目录、18 条馆藏洞察（purchase 10 / idle 1 / duplicate 1 / category_gap 5 / borrowed_hot 1）；`library.db` ≈ 612.8 MiB（约 613 MB，642,592,768 字节）。
关系条数会随重跑变化：导入对每个学者是**替换**三元组而非累加，所以重跑后总数可能小幅不同。

### 红树学人档案清理

```bash
# 默认 dry-run：只打印统计与抽样，不写库
.venv/Scripts/python.exe scripts/clean_scholar_archive.py --sample 10

# 确认后写库：先生成 data/backups/scholar-cleanup-*.db，再裁剪/归档
.venv/Scripts/python.exe scripts/clean_scholar_archive.py --apply

# 按备份恢复（正文、状态、三元组逐列恢复）
.venv/Scripts/python.exe scripts/clean_scholar_archive.py --rollback data/backups/scholar-cleanup-YYYYmmdd-HHMMSS.db
```

规则文件是 `resources/scholar_cleanup_rules.json`：`include_patterns` / `exclude_patterns` /
`min_kept_papers` / `source_prefix`。默认只处理 `libdata:scholar:` 开头的开放数据学人行，
人工整理的 `demo:` 条目不受主题过滤。裁剪过的条目 `is_vectorized=0`，需要重建索引；
归档条目的行与三元组保留，但公开展示、检索与图谱都会隐藏。

设计要点：

- **幂等**：学者以 `source_url = "libdata:scholar:<规范化名>"` 为外部键；馆藏以 `marc_no` 为唯一键。
  重复运行是更新而非重复插入（实测第二次运行报 `created: 10,117, updated: 300`）。
- **分批 + 每批一个会话**：避免大事务触发 SQLite 临时存储需求（见下文）。
- **学者库不调用 LLM**：关系是列，确定性生成，`confidence="high"`，`source_span` 记录原始字段值。
- **两个解析陷阱**（已由 `tests/test_lib_data.py` 锁住）：
  1. `作者单位` 里机构在 `[...]` **之后**，方括号内是作者名 —— 按括号内解析会得到「高频机构 = 人名」；
  2. `论文分类` 是**文献类型**（Article/Review/…34 种），不是学科分类，不要作为学科关系写入图谱。
- **`graph_stats.top_subjects` 必须过滤 `subject_type == "person"`**：`subject` 同时装论文题名，
  而 GBD（全球疾病负担）那类论文有约 900 位共同作者，会完全淹没榜单。
- **读者标识是匿名化占位值，不是真实主键**：读者数据 56,817 行只有 5,183 个唯一 ID（复用 11×），
  78.1% 的 ID 对应多个院系。因此**个性化、兴趣图谱、生命周期无法用这份数据验证**。
- **借阅数据与馆藏目录索书号交集仅 0.8%**（不同时期快照），所以采购缺口只能做**分类级**比较，
  不能做「某本书需求高」的行级结论 —— 该 caveat 写在每条洞察的 `evidence` 里。

## 配置

配置从 `os.getenv()` 读取，并自动加载 **`backend/.env`**（`python-dotenv`）。完整清单见 `.env.example`。

`.env` 与 `.env.example` 的键、顺序和注释保持一致；`.env.example` 中所有密钥留空，
真实密钥只写入已被 gitignore 的 `backend/.env`。

| 环境变量                                 | 默认值                                                         | 说明                                                                                       |
| ---------------------------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `HOST` / `PORT`                          | `127.0.0.1` / `8000`                                           | 监听地址                                                                                   |
| `ONLINE_DATA_MODE`                       | `off`                                                          | 在线数据总开关：`off` 仅本地/演示数据，`on` 启用 OPAC、官网同步与联网搜索                  |
| `RELOAD`                                 | 未设置时 `false`                                               | 热重载（`1/true/yes`）                                                                     |
| `TRUSTED_PROXY_IPS`                      | 空                                                             | 可信反向代理 IP/CIDR；仅其 `X-Forwarded-For` 用于游客限流                                  |
| `SECRET_KEY`                             | 留空 → 自动生成                                                | JWT 密钥，持久化到 `data/runtime/.secret_key`                                              |
| `DATABASE_URL`                           | 留空 → `sqlite+aiosqlite:///` + `<backend>/data/db/library.db` | **仅 SQLite**，其他取值导入即报错                                                          |
| `LLM_PROVIDER`                           | `deepseek`                                                     | `deepseek` / `ollama`                                                                      |
| `DEEPSEEK_API_KEY`                       | 空                                                             | 服务端读取，绝不由浏览器传入                                                               |
| `DEEPSEEK_BASE_URL`                      | `https://api.deepseek.com`                                     | DeepSeek API 地址                                                                          |
| `DEEPSEEK_MODEL`                         | `deepseek-flash`                                               | 当前模型名（`deepseek-v4-flash` 已退役）                                                   |
| `DEEPSEEK_THINKING`                      | `enabled`                                                      | 是否开放「深度思考」开关；每轮默认仍不思考                                                 |
| `DEEPSEEK_REASONING_EFFORT`              | `high`                                                         | 手动开启思考时的强度：`low` / `high` / `max`；思考时不传 `temperature`                     |
| `DEEPSEEK_WEB_SEARCH_MODE`               | `api`                                                          | `api` 直连 Search/Fetch；`server` 由服务端执行联网工具（联网轮次强制思考）                 |
| `DEEPSEEK_SAFETY_CHECK`                  | `off`                                                          | 内容安全审核：`off` / `low` / `high`；`high` 会强制思考                                    |
| `DEEPSEEK_MAX_OUTPUT_TOKENS`             | `0`                                                            | 单轮输出上限（token）；`0` 表示不显式限制                                                  |
| `DEEPSEEK_MAX_INPUT_CHARS`               | `100000`                                                       | 单次 DeepSeek 请求字符上限                                                                 |
| `SPEECH_PROVIDER`                        | `auto`                                                         | 语音引擎：`auto` / `deepseek` / `browser`；`auto` 有 Key 走 DeepSeek，否则浏览器           |
| `DEEPSEEK_TTS_VOICE`                     | `stella`                                                       | TTS 音色：`stella` / `tide`；越界回落到 `stella`                                           |
| `SPEECH_LIMIT`                           | `30`                                                           | 语音限流：10 分钟内 ASR + TTS 合计次数（登录按账号、游客按 IP）                            |
| `ATTACHMENT_PARSER`                      | `local`                                                        | 附件解析：`local` / `deepseek`（Files API，需 Key；要求 `LLM_PROVIDER=deepseek`）          |
| `DEEPSEEK_FILE_PURPOSE`                  | `text_recognition`                                             | Files API 解析方式：`text_recognition` / `rich_layout_recognition`                         |
| `KNOWLEDGE_OCR_PROVIDER`                 | `local`                                                        | 知识库 PDF 识别：`local`（pypdf）/ `deepseek`（OCR，失败回退 pypdf）                       |
| `OLLAMA_BASE_URL`                        | `http://127.0.0.1:11434`                                       | Ollama 地址（刻意用 127.0.0.1，避开 Windows 上 localhost 先解析 `::1`）                    |
| `OLLAMA_CHAT_MODEL`                      | `qwen3.5:4b`                                                   | `LLM_PROVIDER=ollama` 时的对话模型                                                         |
| `EMBEDDING_MODEL`                        | `bge-m3`                                                       | 嵌入模型（始终本地）                                                                       |
| `EMBEDDING_TIMEOUT_SECONDS`              | `120`                                                          | 单次嵌入调用超时；没有上界时 Ollama 挂住会占死线程执行器，检索整体排队                     |
| `LLM_TEMPERATURE`                        | `0.7`                                                          | 思考模式开启时被忽略                                                                       |
| `OLLAMA_MAX_INPUT_CHARS`                 | `6000`                                                         | 本地模型单次请求字符上限                                                                   |
| `LLM_RETRY_COUNT`                        | `2`                                                            | LLM 重试次数                                                                               |
| `RERANKER_MODEL`                         | `BAAI/bge-reranker-v2-m3`                                      | 重排模型                                                                                   |
| `RERANKER_DEVICE`                        | `auto`                                                         | `auto` / `cpu` / `cuda`；CUDA 不可用或加载失败时回退 CPU                                   |
| `RAG_TOP_K`                              | `10`                                                           | 向量召回条数                                                                               |
| `RAG_RERANK_TOP_K`                       | `5`                                                            | 重排后保留条数                                                                             |
| `RAG_RERANK_ENABLED`                     | `1`                                                            | `0` 表示完全关闭重排                                                                       |
| `RAG_RERANK_MAX_CANDIDATES`              | `8`                                                            | 重排候选上限（CPU 约 180ms/候选）                                                          |
| `HF_HOME`                                | `backend/data/hf_cache`                                        | 模型缓存目录；**必须由 config.py 设置**，见下文                                            |
| `HF_ENDPOINT`                            | `https://hf-mirror.com`                                        | 默认走国内镜像；**留空同样是镜像**，只有 `off`（兼容 none/false/0）才回官方 huggingface.co |
| `REFINE_PROVIDER`                        | `deepseek`                                                     | 文档精炼 Provider：`deepseek` / `ollama`                                                   |
| `BOOK_DATA_SOURCE`                       | `db`                                                           | `db` / `online`（OPAC）；`ONLINE_DATA_MODE=on` 时默认 `online`                             |
| `OPAC_BASE_URL`                          | `http://catalog.xujc.com`                                      | OPAC 地址                                                                                  |
| `OPAC_TIMEOUT_SECONDS`                   | `15.0`                                                         | OPAC 超时（秒）                                                                            |
| `LATEST_NEWS_SYNC_ENABLED`               | `1`                                                            | 官网最新消息定时同步（仅 on 模式）                                                         |
| `LATEST_NEWS_SYNC_INTERVAL_HOURS`        | `1.0`                                                          | 最新消息同步间隔（小时）                                                                   |
| `CATALOG_HIGHLIGHTS_SYNC_ENABLED`        | `1`                                                            | 后台同步热门榜与官网书单（仅 on 模式）                                                     |
| `CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS` | `6.0`                                                          | 刷新间隔（小时）                                                                           |
| `OFFICIAL_CONTENT_SYNC_ENABLED`          | `1`                                                            | 后台同步官网服务指南、读者规章与阅读活动档案（仅 on 模式）                                 |
| `OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS`   | `24.0`                                                         | 官网内容同步间隔（小时，最小 1）                                                           |
| `OFFICIAL_CONTENT_MONTHS`                | `24`                                                           | 阅读活动档案回溯月数（1–120）                                                              |
| `WECHAT_SYNC_PROVIDER`                   | `none`                                                         | `api` / `none`；off 模式强制 `none`                                                        |
| `SEARCH_PROVIDER`                        | `bocha`                                                        | `bocha` / `baidu` / `searxng` / `deepseek` / `none`；off 模式强制 `none`                   |
| `SEARCH_TIMEOUT_SECONDS`                 | `10.0`                                                         | 联网搜索超时（秒）                                                                         |
| `BOCHA_API_KEY`                          | 空                                                             | 博查搜索 Key                                                                               |
| `BAIDU_API_KEY`                          | 空                                                             | 百度千帆 Key                                                                               |
| `SEARXNG_BASE_URL`                       | `http://localhost:8080`                                        | 仅 `searxng` Provider 使用                                                                 |
| `DEEPSEEK_SEARCH_API_KEY`                | 空 → 复用 `DEEPSEEK_API_KEY`                                   | Search / Fetch 独立 Key（可选）                                                            |
| `DEEPSEEK_SEARCH_BASE_URL`               | 空 → 复用 `DEEPSEEK_BASE_URL`                                  | 搜索 API 基址（可选）                                                                      |
| `DEEPSEEK_SEARCH_NEED_CONTENT`           | `0`                                                            | 1 = 搜索直接返回正文                                                                       |
| `DEEPSEEK_SEARCH_CONTENT_MAX_CHARS`      | `1200`                                                         | 每条结果正文上限                                                                           |
| `DEEPSEEK_FETCH_ENABLED`                 | `1`                                                            | 0 = 关闭网页抓取工具；off 模式强制关闭                                                     |
| `DEEPSEEK_FETCH_TIMEOUT_SECONDS`         | `20.0`                                                         | Fetch 超时（秒）                                                                           |
| `DEEPSEEK_FETCH_MAX_CHARS`               | `6000`                                                         | 抓取正文上限                                                                               |
| `CORS_ORIGINS`                           | `http://localhost:5173,http://127.0.0.1:5173`                  | 逗号分隔                                                                                   |
| `MAX_UPLOAD_SIZE_MB`                     | `50`                                                           | 上传大小上限                                                                               |

同步任务的面板配置保存在 `sync_settings`，优先于环境变量。

数值型环境变量会在启动时校验并**指名报错**（如 `PORT='abc' is not a valid int`），
而不是抛出难以定位的 `ValueError`。

## SQLite 注意事项

这些 PRAGMA 在 `app/database/session.py` 的 connect 监听器里逐个连接设置，**每一条都不要删**：

| PRAGMA               | 为什么                                                                                                                                                                                                                        |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `foreign_keys=ON`    | SQLite 默认不强制外键，必须逐连接开启                                                                                                                                                                                         |
| `temp_store=MEMORY`  | **缺了它，任何需要临时存储的查询都会失败**：大表 `GROUP BY`/`ORDER BY`、或大批量插入事务，会报 `sqlite3.OperationalError: unable to open database file`（本环境禁用系统临时目录）。错误信息指向数据库文件，实际原因在临时存储 |
| `journal_mode=WAL`   | **默认的 rollback-journal 模式下，一个写者会阻塞所有读者。** 一次重写库就能让登录这种只读请求一起失败                                                                                                                         |
| `busy_timeout=15000` | 等锁 15 秒而不是 Python 默认的 5 秒                                                                                                                                                                                           |
| `synchronous=NORMAL` | WAL 的推荐搭配，保留对应用崩溃的持久性而避免每次提交 fsync                                                                                                                                                                    |

> 用原生 `sqlite3` 写临时脚本时，必须自己执行 `PRAGMA temp_store=MEMORY`；走 SQLAlchemy 的会自动带上。

## 测试与代码规范

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q                  # 1508 个测试，全部离线运行（默认 8 进程并行）
.venv/Scripts/python.exe -m pytest -q -n 0             # 串行跑（排查并行相关问题时用）
.venv/Scripts/python.exe -m ruff check                 # lint（app + tests）
.venv/Scripts/python.exe -m ruff format --check        # 格式检查
```

并行化：`pyproject.toml` 的 `addopts` 是 `-n 8 --dist loadfile`。每个 xdist worker 是
独立进程、有独立 PID，`tests/conftest.py` 据此把库与向量库隔离到 `data/.pytest/p<PID>/`，
worker 之间不共享状态。串行跑耗时明显高于并行，仅在排查并行相关问题时使用。
新增用例不要依赖固定路径的文件或模块级全局状态，细节见 AGENTS.md §10.5。

仓库没有 CI：提交前跑 `python start.py --check`，它按 AGENTS.md §12 的清单依次执行
后端 lint / 格式 / pytest / 文档计数与前端格式 / 守卫 / 构建，任何一步失败即退出非零。

`requirements.txt` 是**直接依赖清单**（带下界、UTF-8），不使用 `pip freeze` 输出。`constraints.txt` 锁定当前已验证的运行时版本（尤其是 chromadb 1.5.9 与 langgraph/langchain 组合）；安装时必须同时使用 `-c constraints.txt`。
开发工具在 `requirements-dev.txt`（`ruff`、`pytest`、`pytest-asyncio`、`pytest-xdist`、`pytest-timeout`）；格式化统一用 `ruff format`。

端到端验收：数据侧跑 `scripts/verify_demo_seed.py`（填充 / 幂等 / 重置全循环），
接口侧起服务后看 `/docs`（需先设 `ENABLE_API_DOCS=true` 并重启）。

## 注意事项

- `DATABASE_URL` 非 SQLite 会在导入时抛 `RuntimeError`，不会静默降级。
- ChromaDB 是同步 API —— 相关调用必须放进 `asyncio.to_thread()`，不要在 `async def` 工具中直接调用；
  客户端关闭由 `_client_lock` 保护。
- **重排模型后台加载 + 有界等待**：`warm_up_async()` 在后台线程加载，调用方用有界的
  `_ready.wait(timeout)`，失败进入冷却期。因此**一个卡住的 HuggingFace 下载不会永久阻塞所有检索**，
  只是降级为按向量分数排序。
- **重排设备由 `RERANKER_DEVICE` 决定，不在代码里硬编码 CUDA。** `auto` 在 CUDA
  可用时使用 GPU；显式 `cuda` 但驱动/显存/加载失败时回退 CPU，并记录实际设备。
  运行时推理异常仍按原有逻辑降级为向量顺序，不会让请求失败。
- **`HF_HOME` 必须由 `app/config.py` 设置，不能放在 `reranker_service`。**
  `huggingface_hub` 在**自己 import 时**读取 `HF_HOME` 并固化为 `constants.HF_HUB_CACHE`，
  之后再设环境变量**完全无效**。`import app.main` 的模块级导入链会先把 `huggingface_hub` 拉进来，
  而 `reranker_service` 是 lifespan 里才导入的 —— 曾经因此把缓存冻结到不可写的
  `~/.cache/huggingface`，重排报 `WinError 5` 并静默降级。
  回归检查：在**干净进程**中 `import app.main`，断言 `constants.HF_HUB_CACHE == os.path.join(HF_HOME, "hub")`。
  另外 Windows 上 `os.access(dir, os.W_OK)` 对坏目录会返回 True，而实际写入抛 `PermissionError` —— 不要信它。
- `AsyncSqliteSaver` 持久化到 `data/checkpoints/checkpoints.db`，每轮对话结束即清理，不做跨会话上下文累积。
- 登录端点使用 `OAuth2PasswordRequestForm`（`multipart/form-data`），**不是 JSON**。
- `MessageRequest.keep_context` 默认为 `true`（前端上下文开关默认开启），设为 `false` 时只发送最后一轮。
- 游客（未登录）请求不会持久化消息、偏好与推荐记录，且其 checkpoint 同样会在回合结束时清理。
- `SECRET_KEY` 未显式设置时自动生成并写入 `data/runtime/.secret_key`；**已知的泄漏密钥会被拒绝启动**。
- `Book.marc_no` 有唯一索引；存量种子书为 NULL（SQLite 允许唯一索引中多个 NULL），无需回填。

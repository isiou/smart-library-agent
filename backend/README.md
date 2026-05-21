# Backend — AI 图书馆智能系统

基于 FastAPI + LangGraph + Ollama 的智能图书馆后端服务。

## 技术栈

| 层       | 技术                                                            |
| -------- | --------------------------------------------------------------- |
| 框架     | FastAPI + Uvicorn                                               |
| LLM 编排 | LangChain + LangGraph (`create_agent`)                          |
| LLM      | Ollama (`ChatOllama`, `OllamaEmbeddings`)                       |
| 重排序   | `sentence-transformers` (`CrossEncoder`, bge-reranker-v2-m3)    |
| 向量库   | ChromaDB (4 个集合)                                             |
| 关系库   | SQLite + SQLAlchemy async (11 张表)；支持 PostgreSQL/MySQL 切换 |
| 认证     | JWT (HS256) + bcrypt                                            |
| 文档     | PyPDF + BeautifulSoup                                           |

## 快速启动

```bash
cd backend
../.venv/Scripts/pip install -r requirements.txt
../.venv/Scripts/python pull_models.py # 拉取 Ollama + HuggingFace 模型
../.venv/Scripts/python seed_data.py   # 初始化数据库 + 测试数据
../.venv/Scripts/python run.py         # 启动服务 http://127.0.0.1:8000
```

Swagger UI: `http://localhost:8000/docs`

## 项目结构

```
backend/
├── run.py                          # Uvicorn 入口 (port 8000)
├── seed_data.py                    # 数据库填充脚本
├── requirements.txt
├── pyproject.toml
└── app/
    ├── main.py                     # FastAPI app + lifespan + router 注册
    ├── config.py                   # 所有配置常量 (os.getenv)
    ├── database/
    │   ├── models.py               # 11 个 SQLAlchemy ORM 模型
    │   ├── sqlite.py               # 异步引擎 + session + 迁移
    │   └── chroma.py               # ChromaDB 客户端 + 集合管理
    ├── routers/
    │   ├── health.py               # GET /api/v1/health
    │   ├── auth.py                 # POST /api/v1/auth/login
    │   ├── chat.py                 # 6 个端点 (会话 CRUD + SSE 消息流)
    │   ├── books.py                # 3 个端点 (搜索/详情/位置)
    │   ├── regulations.py          # 5 个端点 (搜索+CRUD)
    │   ├── knowledge.py            # 8 个端点 (CRUD + PDF/微信上传 + 索引)
    │   ├── admin.py                # GET /api/v1/admin/stats
    │   └── memory.py               # 7 个端点 (上下文/画像/反馈/重置)
    ├── services/
    │   ├── llm_service.py          # ChatOllama 单例
    │   ├── embedding_service.py    # OllamaEmbeddings 单例
    │   ├── rag_service.py          # RAG 检索/嵌入/删除
    │   ├── reranker_service.py     # CrossEncoder 懒加载重排序
    │   ├── document_service.py     # PDF 提取/微信爬取/分块
    │   ├── checkpoint_service.py   # AsyncSqliteSaver 管理 (支持 PostgreSQL 切换)
    │   ├── agent_executor.py       # AgentExecutor 抽象接口 (ABC)
    │   ├── agent_service.py        # Agent 门面
    │   ├── memory_store.py         # SQLite 持久化的 LangGraph BaseStore
    │   ├── recommendation_feedback_service.py  # 推荐反馈与 RecommendationRecord 匹配
    │   └── executors/
    │       ├── react_executor.py   # LangGraphReactExecutor (create_agent + AsyncSqliteSaver)
    │       └── custom_graph_executor.py  # 自定义 StateGraph 占位
    ├── prompts/
    │   ├── __init__.py             # CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE + 精炼提示 导出
    │   ├── chat_prompt.py          # 可配置的系统提示和工具指导
    │   └── format_test.md          # 工具调用格式规范参考
    ├── tools/
    │   ├── registry.py             # ToolRegistry (注册/获取/初始化)
    │   ├── utility_tools.py        # get_current_datetime
    │   ├── book_search.py          # search_books
    │   ├── book_detail.py          # get_book_detail
    │   ├── book_location.py        # get_book_location (marc_no/call_no/title)
    │   ├── book_recommend.py       # recommend_books (含类别别名映射)
    │   ├── knowledge_search.py     # search_knowledge_base (RAG)
    │   ├── regulation_query.py     # query_regulations
    │   ├── memory_tools.py         # get_my_preferences + remember_user_preference + log_recommendation_feedback
    │   └── online_search.py        # search_books_online (SearXNG)
    ├── schemas/
    │   ├── common.py               # ErrorResponse
    │   ├── book.py                 # Book/Location 响应
    │   ├── chat.py                 # Session/Message 请求和响应
    │   ├── knowledge.py            # 知识条目 CRUD 模式
    │   ├── memory.py               # 上下文/画像/反馈模式
    │   └── regulation.py           # 规章 CRUD 模式
    └── utils/
        ├── auth.py                 # JWT/bcrypt + get_current_user/get_optional_user + require_admin
        ├── chunker.py              # RecursiveCharacterTextSplitter (中文优化)
        ├── context.py              # ContextVar 线程安全用户 ID 载体
        ├── sql.py                  # SQL LIKE 转义工具
        └── sse.py                  # SSE 事件格式化
```

## 数据库模型

### SQLite 表 (11 张)

| 表                       | 主要字段                                                                                  |
| ------------------------ | ----------------------------------------------------------------------------------------- |
| `users`                  | id, username, password_hash, full_name, role, department, major, grade, preferences(JSON) |
| `locations`              | id, floor, section, shelf, description                                                    |
| `books`                  | id, title, author, isbn, category, description, location_id(FK), status                   |
| `regulations`            | id, title, content, category, effective_date                                              |
| `knowledge_entries`      | id, title, content, category, source, is_vectorized                                       |
| `chat_sessions`          | id(UUID), user_id(FK), title, created_at, updated_at                                      |
| `chat_messages`          | id, session_id(FK), role, content, tools_used, retrieved_docs                             |
| `borrowing_records`      | id, user_id(FK), book_id(FK), borrowed_at, returned_at, due_date, status                  |
| `user_preference_tags`   | id, user_id(FK), tag, weight, source                                                      |
| `recommendation_records` | id, user_id(FK), query_context, keywords_used(JSON), recommended_books(JSON), accepted    |
| `user_memory_entries`    | id, user_id(FK), namespace, key, value(JSON)                                              |

### ChromaDB 集合 (4 个)

`knowledge_entries`, `book_info`, `regulations`, `faq`

## API 端点

### Health

| 方法 | 路径             | 认证 | 说明     |
| ---- | ---------------- | ---- | -------- |
| GET  | `/api/v1/health` | 否   | 健康检查 |

### Auth

| 方法 | 路径                 | 认证 | 说明                  |
| ---- | -------------------- | ---- | --------------------- |
| POST | `/api/v1/auth/login` | 否   | 登录，返回 JWT + user |

### Chat

| 方法   | 路径                                  | 认证 | 说明              |
| ------ | ------------------------------------- | ---- | ----------------- |
| POST   | `/api/v1/chat/sessions`               | 是   | 创建会话          |
| GET    | `/api/v1/chat/sessions`               | 是   | 列出用户会话      |
| DELETE | `/api/v1/chat/sessions/{id}`          | 是   | 删除会话          |
| DELETE | `/api/v1/chat/sessions`               | 是   | 删除所有会话      |
| POST   | `/api/v1/chat/messages`               | 是   | 发送消息 (SSE 流) |
| GET    | `/api/v1/chat/sessions/{id}/messages` | 是   | 获取历史消息      |

### Books

| 方法 | 路径                          | 认证             | 说明                         |
| ---- | ----------------------------- | ---------------- | ---------------------------- |
| GET  | `/api/v1/books/search`        | 可选（游客）     | 搜索图书 (q/author/category) |
| GET  | `/api/v1/books/{book_id}`     | 可选（游客）     | 图书详情含位置               |
| GET  | `/api/v1/books/{book_id}/location` | 可选（游客） | 图书位置                     |

### Regulations

| 方法   | 路径                                 | 认证             | Admin | 说明         |
| ------ | ------------------------------------ | ---------------- | ----- | ------------ |
| GET    | `/api/v1/regulations/search`         | 可选（游客）     | —     | 搜索规章     |
| GET    | `/api/v1/regulations/{regulation_id}` | 可选（游客）     | —     | 规章详情     |
| POST   | `/api/v1/regulations`                | 是               | 是    | 创建规章     |
| PUT    | `/api/v1/regulations/{regulation_id}` | 是               | 是    | 更新规章     |
| DELETE | `/api/v1/regulations/{regulation_id}` | 是               | 是    | 删除规章     |
| POST   | `/api/v1/regulations/{regulation_id}/reindex` | 是       | 是    | 重建向量索引 |
| POST   | `/api/v1/regulations/reindex-all`    | 是               | 是    | 全部重建索引 |

### Knowledge

| 方法   | 路径                                       | 认证             | Admin | 说明                 |
| ------ | ------------------------------------------ | ---------------- | ----- | -------------------- |
| GET    | `/api/v1/knowledge`                        | 可选（游客）     | —     | 列出条目 (分页/筛选) |
| POST   | `/api/v1/knowledge`                        | 是               | 是    | 创建条目             |
| PUT    | `/api/v1/knowledge/{entry_id}`             | 是               | 是    | 更新条目             |
| DELETE | `/api/v1/knowledge/{entry_id}`             | 是               | 是    | 删除条目             |
| POST   | `/api/v1/knowledge/upload-pdf`             | 是               | 是    | 上传 PDF             |
| GET    | `/api/v1/knowledge/upload-pdf/{entry_id}/status` | 是         | 是    | 查询 PDF 处理状态    |
| POST   | `/api/v1/knowledge/import-wechat`          | 是               | 是    | 导入微信文章         |
| POST   | `/api/v1/knowledge/{entry_id}/reindex`     | 是               | 是    | 重建索引             |
| POST   | `/api/v1/knowledge/reindex-all`            | 是               | 是    | 全部重建索引         |

### Admin

| 方法 | 路径                  | 认证 | Admin | 说明     |
| ---- | --------------------- | ---- | ----- | -------- |
| GET  | `/api/v1/admin/stats` | 是   | 是    | 系统统计 |

### Memory

| 方法   | 路径                                     | 认证 | 说明            |
| ------ | ---------------------------------------- | ---- | --------------- |
| POST   | `/api/v1/memory/context/clear`           | 是   | 清除短期上下文  |
| POST   | `/api/v1/memory/context/persist`         | 是   | 短期→持久       |
| GET    | `/api/v1/memory/context`                 | 是   | 获取上下文      |
| POST   | `/api/v1/memory/context`                 | 是   | 创建/更新上下文 |
| GET    | `/api/v1/memory/profile`                 | 是   | 用户完整画像    |
| POST   | `/api/v1/memory/recommendation/feedback` | 是   | 推荐反馈        |
| DELETE | `/api/v1/memory/reset`                   | 是   | 重置长期记忆    |

## 服务层

### Agent 执行器抽象

- `AgentExecutor` (ABC) — 接口：`initialize()`, `run_stream()`, `get_state()`, `clear_state()`, `shutdown()`
- `LangGraphReactExecutor` — 默认实现，使用 `create_agent` + `AsyncSqliteSaver` + `LibraryMemoryStore`
- `CustomStateGraphExecutor` — 占位，`NotImplementedError`
- 切换方式：`AgentService.set_executor_class(CustomStateGraphExecutor)`
- Checkpoint 后端可通过 `CHECKPOINT_BACKEND` 环境变量切换 (`sqlite` / `postgres`)

### 长期记忆 (LibraryMemoryStore)

实现 LangGraph `BaseStore`，SQLite 持久化。

Namespace 设计：

```
("users", "{id}", "profile") → 用户画像摘要
("users", "{id}", "preferences") → 偏好标签 (从 user_preference_tags 聚合)
("users", "{id}", "borrowing") → 借阅历史
("users", "{id}", "interests") → 提取的兴趣
("users", "{id}", "context") → 用户上下文 (persistent/short_term)

```

### 个性化系统提示构建

`LangGraphReactExecutor._build_user_context()` 合并：

1. `CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE` (从 `app/prompts/chat_prompt.py` 加载的可配置提示)
2. 用户 ORM 字段 (院系/专业/年级/兴趣)
3. `get_user_profile_text()` → 偏好标签 (含权重) + 借阅类别
4. LibraryMemoryStore 持久上下文

### RAG 流程

查询 → `OllamaEmbeddings` → ChromaDB 搜索 (top_k=10) → `CrossEncoder` 重排序 (top 5) → LLM 上下文

## 工具列表

| #  | 名称                          | 描述                         | 类型          |
| -- | ----------------------------- | ---------------------------- | ------------- |
| 1  | `search_books`                | 图书检索 (title/author/ISBN) | async         |
| 2  | `get_book_detail`             | 图书详情（含同类推荐）       | async         |
| 3  | `get_book_location`           | 图书物理位置 (marc_no优先)   | async         |
| 4  | `recommend_books`             | 馆藏推荐 (类别/关键词)       | async         |
| 5  | `get_current_datetime`        | 当前日期时间（北京时间）     | sync          |
| 6  | `search_knowledge_base`       | 知识库 RAG 检索              | sync (线程池) |
| 7  | `query_regulations`           | 规章 RAG 检索                | sync (线程池) |
| 8  | `get_my_preferences`          | 获取当前用户偏好画像         | async         |
| 9  | `remember_user_preference`    | 记录偏好到长期记忆           | async         |
| 10 | `log_recommendation_feedback` | 推荐反馈记录                 | async         |
| 11 | `search_books_online`         | 联网搜索 (SearXNG)           | sync          |

## 配置

| 环境变量             | 默认值                                   | 说明                                     |
| -------------------- | ---------------------------------------- | ---------------------------------------- |
| `OLLAMA_BASE_URL`    | `http://localhost:11434`                 | Ollama 地址                              |
| `CHAT_MODEL`         | `qwen3.5:4b`                             | 对话模型                                 |
| `EMBEDDING_MODEL`    | `bge-m3`                                 | 嵌入模型                                 |
| `RERANKER_MODEL`     | `BAAI/bge-reranker-v2-m3`                | 重排序模型                               |
| `HF_ENDPOINT`        | `https://hf-mirror.com`                  | HuggingFace 镜像                         |
| `DATABASE_URL`       | `sqlite+aiosqlite:///../data/library.db` | 数据库连接（支持 PostgreSQL/MySQL）      |
| `CHECKPOINT_BACKEND` | `sqlite`                                 | Checkpoint 后端 (`sqlite` 或 `postgres`) |
| `DEEPSEEK_MODEL`     | `deepseek-v4-flash`                      | DeepSeek 文档精炼模型                    |
| `DEEPSEEK_BASE_URL`  | `https://api.deepseek.com`               | DeepSeek API 地址                        |
| `SECRET_KEY`         | (硬编码)                                 | JWT 密钥 — 生产环境必须覆盖              |
| `CORS_ORIGINS`       | `http://localhost:5173`                  | 跨域来源                                 |
| `MAX_UPLOAD_SIZE_MB` | `50`                                     | 上传大小限制                             |
| `RELOAD`             | `false`                                  | 热重载 (1/true/yes)                      |

## 注意事项

- 无 `.env` 文件 — 配置从 `os.getenv()` 直接读取
- ChromaDB 是同步 API — sync 工具在 LangGraph 线程池中执行，切勿在 `async def` 工具中直接调用
- 重排序模型懒加载 — 首次使用时下载，使用 `threading.Event` 确保线程安全等待
- `AsyncSqliteSaver` 持久化到 `data/checkpoints.db` — 服务器重启后状态保留
- 数据库迁移就绪 — 设置 `DATABASE_URL` 即可切换到 PostgreSQL/MySQL
- Checkpoint 迁移就绪 — 设置 `CHECKPOINT_BACKEND=postgres` (需先安装 `langgraph-checkpoint-postgres`)
- 登录端口使用 `OAuth2PasswordRequestForm` (multipart/form-data)，不是 JSON
- `keep_context` schema 默认值为 `False`（每次对话独立），前端可通过开关覆盖

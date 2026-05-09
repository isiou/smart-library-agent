# AI 图书馆智能系统 — 新会话接手文档

## 一句话概述

基于 Ollama 本地大模型 + LangGraph Agent + Vue 3 的智能图书馆助手。11 个工具、36 个 API 端点、7 个前端页面。支持游客模式。

---

## 5 分钟启动

```bash
# 后端 (http://127.0.0.1:8000)
cd backend && ../.venv/Scripts/python.exe run.py

# 前端 (http://localhost:5173)
cd frontend && npm run dev
```

测试账号：`admin` / `student1` / `student2`，密码都是 `123456`。

---

## 代码全景

```
backend/app/
├── main.py                 # FastAPI app、lifespan、CORS、路由注册
├── config.py               # 所有环境变量（os.getenv）、目录常量
├── database/
│   ├── models.py           # 11 个 SQLAlchemy ORM 模型
│   ├── sqlite.py           # 异步引擎、session、外键 PRAGMA、迁移
│   └── chroma.py           # ChromaDB 客户端单例、4 个集合
├── routers/                # 9 个路由模块、36 个端点
│   ├── chat.py             # SSE 流式聊天（核心）、游客模式
│   ├── books.py            # 图书搜索（可选认证）
│   ├── borrowing.py        # 个人借阅记录
│   ├── regulations.py      # 规章查询 + 管理 CRUD
│   ├── knowledge.py        # 知识库 CRUD + PDF 上传 + 向量化
│   ├── memory.py           # 长期记忆 API
│   ├── admin.py            # 管理后台（stats + books/users/borrowing CRUD）
│   ├── auth.py             # 登录
│   └── health.py           # 健康检查
├── services/
│   ├── agent_service.py    # Agent 门面（单例、executor 管理）
│   ├── checkpoint_service.py # AsyncSqliteSaver 管理（双检锁）
│   ├── memory_store.py     # LibraryMemoryStore（LangGraph BaseStore 实现）
│   ├── llm_service.py      # ChatOllama 单例
│   ├── embedding_service.py # OllamaEmbeddings 单例
│   ├── rag_service.py      # RAG 检索/嵌入/删除（同步，在线程池调用）
│   ├── reranker_service.py # CrossEncoder 懒加载（threading.Event）
│   ├── document_service.py # PDF 解析、微信爬取、DeepSeek 精炼
│   ├── agent_executor.py   # AgentExecutor ABC 接口
│   └── executors/
│       ├── react_executor.py  # LangGraph create_agent 实现
│       └── custom_graph_executor.py  # 占位
├── tools/                  # 11 个 LangChain @tool
│   ├── registry.py         # ToolRegistry（注册/获取）
│   ├── utility_tools.py    # get_current_datetime
│   ├── book_search.py      # search_books
│   ├── book_detail.py      # get_book_detail（含同作者、同类推荐）
│   ├── book_location.py    # get_book_location
│   ├── book_recommend.py   # recommend_books（类别别名 + 多层回退）
│   ├── knowledge_search.py # search_knowledge_base（RAG）
│   ├── regulation_query.py # query_regulations（RAG）
│   ├── online_search.py    # search_books_online（SearXNG）
│   └── memory_tools.py     # get_my_preferences / remember / log_feedback
├── prompts/
│   ├── chat_prompt.py      # CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE
│   └── document_prompt.py  # REFINE_PROMPT + DEEPSEEK_JSON_PROMPT
├── schemas/                # Pydantic v2 请求/响应模型
└── utils/
    ├── auth.py             # JWT + bcrypt、get_current_user、get_optional_user、require_admin
    ├── sse.py              # SSE 事件格式化
    ├── chunker.py          # RecursiveCharacterTextSplitter 中文优化
    └── context.py          # current_user_id contextvar（工具获取当前用户）
```

```
frontend/src/
├── views/                  # 7 个页面
│   ├── ChatView.vue        # 核心对话页
│   ├── BookSearchView.vue  # 图书检索
│   ├── BorrowingView.vue   # 借阅记录
│   ├── RegulationView.vue  # 规章查询
│   ├── KnowledgeManageView.vue # 知识库管理
│   ├── AdminDashboard.vue  # 管理仪表盘（4 标签）
│   └── LoginView.vue       # 登录页（已改为弹窗，备用）
├── components/
│   ├── layout/             # AppLayout、NavBar、SideBar
│   ├── chat/               # MessageList、ChatBubble、ChatInput、ToolCallCard、MemoryPanel 等
│   └── common/             # AppIcon（19 个 SVG 图标）、LoginModal、ConfirmDialog
├── stores/                 # Pinia setup stores（5 个）
│   ├── auth.js             # 认证状态 + localStorage 同步
│   ├── chat.js             # 聊天 + SSE 流状态（最复杂）
│   ├── books.js            # 图书搜索
│   ├── borrowing.js        # 借阅记录
│   └── knowledge.js        # 知识库管理
├── api/                    # Axios 模块（8 个）
│   ├── client.js           # 共享 axios 实例（拦截器、401 处理）
│   └── *.js                # 每个模块一个文件
├── router/index.js         # Vue Router（7 条路由 + beforeEach 守卫）
└── style.css               # 全局 CSS 变量 + 工具类 + 动画
```

---

## 核心数据流

### 聊天请求（最重要的一条链路）

```
前端 ChatInput 提交 → chatStore.sendMessage()
  → fetch POST /api/v1/chat/messages (SSE)
    → chat.py send_message()
      → get_optional_user() (游客 if no token)
      → 登录用户: 加载会话历史、保存用户消息到 DB
      → 游客: chat_history = [当前消息]
      → current_user_id.set(uid)  # contextvar
      → AgentService.run_stream()
        → _get_executor() (双检锁单例)
        → LangGraphReactExecutor._ensure_initialized() (双检锁)
        → asyncio.timeout(120):
          → astream_events(version="v2")
          → event 解析: on_tool_start → on_tool_end → on_chat_model_stream
          → yield {type: "token"/"tool_call"/"tool_result"/"error"/"done"}
      → 登录用户: 持久化记忆事件 + 保存助手消息 + 清除 checkpoint
      → 游客: yield done，不持久化
    → SSE text/event-stream → 前端 fetch ReadableStream 解析
```

### 推荐链路

```
用户: "推荐书"
  → get_my_preferences (读 UserPreferenceTag + BorrowingRecord)
  → recommend_books("科幻, Python")
  → 用户: "《三体》怎么样？"
  → get_book_detail("三体") (详情 + 同作者 + 同类)
  → 用户: "不错，感兴趣"
  → log_recommendation_feedback
```

### 认证模型

```
无 token → get_optional_user → None (游客)
  → 可浏览图书/规章、可聊天（不持久化）
  → 受限页面 -> 重定向 /chat?login=1 → 弹窗登录

有 token → get_optional_user / get_current_user → User ORM
  → 全部功能
  → role="admin" → 管理功能
```

---

## 关键设计决策

| 决策               | 说明                                                                                                                                                        |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| AsyncSqliteSaver   | 持久化 checkpoint，`reset()` 在每次对话结束后清除。双检锁防竞态                                                                                             |
| LibraryMemoryStore | 实现 LangGraph BaseStore，仅用 async 方法（aput/aget/asearch/alist_namespaces）。sync 方法和 batch/abatch 为死代码                                          |
| RAG 同步调用       | `RAGService` 方法均为同步，调用方必须用 `asyncio.to_thread()` 包裹                                                                                          |
| ChromaDB 同步      | `search_knowledge_base` 和 `query_regulations` 是 `def`（非 async），LangGraph 在线程池执行                                                                 |
| 记忆工具架构       | `remember_user_preference` 和 `log_recommendation_feedback` 是 stub（返回确认字符串），实际持久化在 SSE 流结束后由 chat.py 的 `_persist_memory_events` 执行 |
| 游客聊天           | `current_user=None` 时跳过所有 DB 写入、记忆持久化和 checkpoint 清除                                                                                        |
| 前端 SSE           | 用 raw `fetch` + `ReadableStream` 手动解析，不用 EventSource（需要 POST）                                                                                   |
| `.env`             | 可选加载（`python-dotenv`），放在项目根目录。没有 `.env` 也能用默认值启动                                                                                   |
| SQLite 外键        | 通过 SQLAlchemy event listener 启用 `PRAGMA foreign_keys=ON`                                                                                                |
| 认证可选           | `oauth2_scheme_optional`（`auto_error=False`），无 token 不报错，返回 None                                                                                  |

---

## 必须知道的陷阱

1. **`create_agent` 不是标准 API**：是从 `langchain.agents` 导入的自定义版本，不要改成 `create_react_agent`
2. **ChromaDB 绝不能从 async 直接调**：会阻塞事件循环。工具用 `def` 让 LangGraph 放线程池；路由用 `asyncio.to_thread()`
3. **`\x00` 是 namespace 分隔符**：`memory_store.py` 和 `memory.py` 都用 `\x00`，不要用 `/`
4. **`CLAUDE.md` 是自动加载的**：系统提示中的项目指令来自此文件，修改它会影响后续所有会话行为
5. **`SECRET_KEY` 有默认值**：生产环境必须设置环境变量覆盖，否则 JWT 不安全（启动时有警告但不会阻止）
6. **`keep_context` schema 默认 False**：前端 toggle 默认 True，前后端默认值不一致
7. **`ASYNCIO.TIMEOUT(120)` 包裹了 `astream_events`**：2 分钟超时，Ollama 挂住时不会永久阻塞
8. **前端登录是弹窗模式**：`/login` 路由已重定向到 `/chat`。NavBar 右上角按钮触发 LoginModal
9. **Memory tools 是 stub**：它们只返回确认消息，不写 DB。真正的持久化在 chat.py 流结束之后
10. **`ToolCallCard.vue` 的 `TOOL_META` 映射表**：新增工具必须在此注册图标和中文标签，否则显示旋转 loader

---

## 当前状态 (2026-05-09)

### 最新完成

- 管理后台 P0（图书/用户/借阅 CRUD）
- 游客模式（可选认证、弹窗登录）
- 提示词全面优化（中文标点规范化）
- 竞态修复（checkpoint_service / agent_service / react_executor 双检锁）
- `asyncio.timeout(120)` 防死锁
- `get_book_detail` 工具（第 11 个）
- 借阅记录页面

### 已知待做

- `search_books_online` 已通过 SearXNG 实现（需要 Docker 运行 SearXNG）
- 真正的借书/还书工具（等接入生产数据库）
- PostgreSQL 迁移（`DATABASE_URL` 和 `CHECKPOINT_BACKEND` 已预留接口）
- `memory_store.py` 的 `abatch`/`batch` 是死代码（仅有的 async 方法已足够）

---

## 快速验证

```bash
# 后端健康检查
curl http://localhost:8000/api/v1/health

# 游客搜索图书
curl "http://localhost:8000/api/v1/books/search?q=Python"

# 管理员登录 + 统计
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin&password=123456"
```

```bash
# Python 代码检查
cd backend && ruff check .

# 前端构建
cd frontend && npm run build
```

Swagger：`http://localhost:8000/docs`

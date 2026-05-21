# AI 图书馆智能系统

基于 Ollama 本地大模型的智能图书馆助手，支持图书检索、规章查询、个性化推荐和长期记忆。

## 技术栈

| 层       | 技术                                 |
| -------- | ------------------------------------ |
| 对话模型 | `qwen3.5:4b`（Ollama 本地）          |
| 向量化   | `bge-m3`（BAAI 多语言嵌入）          |
| 重排序   | `bge-reranker-v2-m3`（CrossEncoder） |
| 后端框架 | FastAPI + Uvicorn（Python async，纯同步代码运行于线程池） |
| LLM 编排 | LangChain + LangGraph（ReAct Agent） |
| 向量库   | ChromaDB（嵌入式持久化）             |
| 业务库   | SQLite + SQLAlchemy async（11 张表） |
| 认证     | JWT (HS256) + bcrypt                 |
| 前端框架 | Vue 3 + Vite + Pinia + Vue Router    |
| Python   | 3.12+                                |

## 快速启动

```bash
# 1. 拉取模型（Ollama + HuggingFace 镜像加速）
cd backend
../.venv/Scripts/python pull_models.py

# 2. 初始化
../.venv/Scripts/pip install -r requirements.txt
../.venv/Scripts/python seed_data.py

# 3. 启动后端 (http://127.0.0.1:8000, Swagger: /docs)
../.venv/Scripts/python run.py

# 4. 启动前端 (http://localhost:5173)
cd ../frontend
npm install && npm run dev
```

**测试账号**：

| 账号       | 密码     | 角色   | 说明                              |
| ---------- | -------- | ------ | --------------------------------- |
| `admin`    | `123456` | 管理员 | 完整权限                          |
| `student1` | `123456` | 学生   | 张三，软件工程，偏好科幻/编程     |
| `student2` | `123456` | 学生   | 李四，中国古代文学，偏好古典/历史 |

## 功能

### 智能对话（核心）

- 自然语言图书检索、规章查询、借阅咨询
- **11 个工具**：时间查询、偏好画像、图书搜索、图书详情、位置查询、馆内推荐、知识库 RAG、规章查询、联网搜索、偏好记忆、推荐反馈
- **SSE 流式通信**：前端采用原生 `fetch` + `AbortController` 实现，提供对流的精准中断和长连接控制。
- **长期记忆**：跨会话持久化用户画像、偏好标签（带权重）、借阅历史。
- **游客模式**：借助 FastAPI 的 `get_optional_user` 依赖，未登录用户可顺畅浏览图书、规章及体验对话（不持久化）。

### 个性化推荐

- 结合院系/专业/借阅记录/偏好标签，自动生成个性化推荐关键词。
- 推荐 → 兴趣 → 详情展开 → 反馈记录的完整链路。
- **反馈匹配机制**：用户兴趣反馈会自动检索匹配该用户最近的 20 条 `RecommendationRecord`（推荐记录），精准更新其偏好权重。

### 图书检索 & 规章管理 (支持 OPAC 集成)

- 多字段搜索（书名/作者/ISBN/分类）+ 物理位置。
- **真实 OPAC 数据对接**：通过配置 `BOOK_DATA_SOURCE=online`，系统图书查询（详情/位置/检索/推荐）可实时路由并调用真实的 OPAC API（如 `http://catalog.xujc.com`）。
- 管理员可增删改本地存储的图书和规章制度。

### 借阅管理

- 个人借阅记录查看
- 管理员可管理全部借阅记录、确认归还

### 知识库（管理员）

- 创建/编辑/删除条目，PDF 上传自动向量化，微信公众号文章导入
- DeepSeek 精炼 + 向量索引管理

### 管理仪表盘（管理员）

- 概览统计（图书/规章/知识/借阅/用户/会话）
- 图书管理（CRUD）
- 用户管理（CRUD + 重置密码）
- 借阅管理（全部记录 + 归还）

## API 端点一览

| 前缀                  | 端点数量 | 认证             | Admin  |
| --------------------- | -------- | ---------------- | ------ |
| `/api/v1/health`      | 1        | 否               | —      |
| `/api/v1/auth`        | 1        | 否               | —      |
| `/api/v1/chat`        | 6        | 可选（游客）     | —      |
| `/api/v1/books`       | 3        | 可选（游客）     | —      |
| `/api/v1/regulations` | 7        | GET 可选，CUD 需 | CUD 需 |
| `/api/v1/borrowing`   | 1        | 是               | —      |
| `/api/v1/knowledge`   | 9        | GET 可选，CUD 需 | CUD 需 |
| `/api/v1/memory`      | 7        | 是               | —      |
| `/api/v1/admin`       | 11       | 是               | 是     |

Swagger 文档：`http://localhost:8000/docs`

## 环境变量

| 变量                 | 默认值                         | 说明                                      |
| -------------------- | ------------------------------ | ----------------------------------------- |
| `OLLAMA_BASE_URL`    | `http://localhost:11434`       | Ollama 服务地址                           |
| `CHAT_MODEL`         | `qwen3.5:4b`                   | LLM 对话模型                              |
| `EMBEDDING_MODEL`    | `bge-m3`                       | 嵌入模型                                  |
| `LLM_TEMPERATURE`    | `0.7`                          | LLM 温度参数                              |
| `SECRET_KEY`         | (内置)                         | JWT 签名密钥（生产环境必须覆盖）          |
| `CORS_ORIGINS`       | `http://localhost:5173`        | 前端跨域来源                              |
| `DATABASE_URL`       | `sqlite+aiosqlite:///../data/` | 数据库连接（支持 PostgreSQL/MySQL 切换）  |
| `CHECKPOINT_BACKEND` | `sqlite`                       | Checkpoint 后端（默认依赖 AsyncSqliteSaver，可选 `postgres`） |
| `BOOK_DATA_SOURCE`   | `db`                           | 图书数据源（`db` 为本地数据库，`online` 为真实 OPAC 接口） |
| `CATALOG_API_BASE`   | (无)                           | 当 BOOK_DATA_SOURCE 为 online 时的 OPAC 系统地址，例如 `http://catalog.xujc.com` |
| `SEARXNG_BASE_URL`   | `http://localhost:8080`        | SearXNG 联网搜索地址                      |
| `DEEPSEEK_MODEL`     | `deepseek-v4-flash`            | DeepSeek 文档精炼模型                     |
| `DEEPSEEK_BASE_URL`  | `https://api.deepseek.com`     | DeepSeek API 地址                         |
| `HF_ENDPOINT`        | `https://hf-mirror.com`        | HuggingFace 镜像站                        |
| `VITE_API_BASE_URL`  | `http://localhost:8000/api/v1` | 前端 API 地址                             |

## 权限矩阵

| 角色   | 可见页面                               | 权限                                         |
| ------ | -------------------------------------- | -------------------------------------------- |
| 游客   | 智能对话、图书检索、规章查询（3 页）   | 浏览和对话，不持久化                         |
| 学生   | 智能对话、图书检索、规章查询、借阅记录 | 查看 + 对话 + 个性化                         |
| 管理员 | 全部 7 页                              | 全部操作（含知识库/规章/图书/用户/借阅管理） |

## 部署

校园内网部署请参阅 **[DEPLOY.md](DEPLOY.md)**，包含：

- 系统架构图（单机 / 分离 / 集群）
- Docker Compose 一键部署
- 手动部署（Linux / Windows）
- Nginx 反向代理配置
- systemd 服务配置
- 备份与故障排查

## 项目结构

```
ai-library-ollama/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI + lifespan
│   │   ├── config.py            # 配置常量
│   │   ├── database/            # models, sqlite, chroma
│   │   ├── routers/             # 9 个路由模块（36 个端点）
│   │   ├── services/            # Agent, RAG, Memory, Checkpoint...
│   │   │   └── executors/       # AgentExecutor ABC + 实现
│   │   ├── prompts/             # 系统提示 + 工具指导 + 文档精炼提示 + format_test.md
│   │   ├── tools/               # 11 个 LangChain @tool (含 registry)
│   │   ├── schemas/             # Pydantic v2 模型 (含 memory.py)
│   │   └── utils/               # Auth, Chunker, SSE, Context, SQL
│   ├── seed_data.py
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── views/               # 7 个页面
│       ├── components/          # layout/chat/common/knowledge
│       ├── stores/              # 5 个 Pinia Store
│       ├── api/                 # 8 个 API 模块
│       └── router/              # 路由 + 守卫
├── .env.example                 # 环境变量模板
├── DEPLOY.md                    # 部署文档
├── CLAUDE.md                    # AI 助手指南 (Claude Code)
├── AGENTS.md                    # AI 助手指南 (OpenCode)
└── README.md
```

详细文档见 `backend/README.md`、`frontend/README.md` 和 `DEPLOY.md`。

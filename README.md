# AI 图书馆智能系统

基于本地大模型的图书馆综合智能化平台，集成智能问答、RAG 知识检索、Tool Calling 工具调用、图书查询、规章搜索、知识库管理等能力。

## 技术栈

| 层级       | 技术                                  |
| ---------- | ------------------------------------- |
| 对话模型   | qwen3.5:4b（通过 Ollama 本地运行）    |
| 向量化模型 | bge-m3（BAAI 多语言嵌入模型）         |
| 重排模型   | bge-reranker-v2-m3（BAAI 交叉编码器） |
| 后端框架   | FastAPI + Uvicorn（Python 异步）      |
| LLM 编排   | LangChain + LangGraph（ReAct Agent）  |
| 向量数据库 | ChromaDB（嵌入式持久化）              |
| 业务数据库 | SQLite + SQLAlchemy（异步）           |
| 前端框架   | Vue 3 + Vite + Pinia + Vue Router     |
| Python     | 3.14                                  |

## 功能

- **智能对话** — 基于 qwen3.5:4b 的流式 SSE 对话，支持多轮会话管理
- **RAG 知识检索** — PDF 文档上传、微信公众号文章爬取、手动录入，自动向量化并支持语义搜索
- **Tool Calling** — LangGraph ReAct Agent 自动编排工具调用链（找书 → 查位置 → 推荐）
- **图书检索** — 按书名/作者/ISBN 搜索，查看馆藏位置和借阅状态
- **规章查询** — 按分类浏览或关键词搜索图书馆规章制度
- **知识库管理** — 可视化后台，支持 CRUD、PDF 上传、公众号导入
- **管理仪表盘** — 系统数据统计概览

## 快速开始

### 1. 环境要求

- Python 3.14+
- Node.js 18+
- [Ollama](https://ollama.com) 已安装并运行

### 2. 拉取模型

```bash
ollama pull qwen3.5:4b      # 对话模型 (~3.4GB)
ollama pull bge-m3           # 向量化模型 (~1.2GB)
```

首次启动时，重排模型 `bge-reranker-v2-m3` 会自动从 HuggingFace 下载。

### 3. 安装依赖

```bash
# 后端 — 使用项目自带的虚拟环境
.venv/Scripts/pip.exe install -r backend/requirements.txt

# 前端
cd frontend && npm install
```

### 4. 初始化数据（可选）

```bash
cd backend && ../.venv/Scripts/python.exe seed_data.py
```

将写入 22 本图书、10 条规章制度、8 条知识库条目。

### 5. 启动服务

```bash
# 终端 1 — 后端
cd backend && ../.venv/Scripts/python.exe run.py
# → http://127.0.0.1:8000
# Swagger 文档: http://127.0.0.1:8000/docs

# 终端 2 — 前端
cd frontend && npm run dev
# → http://localhost:5173
```

## 项目结构

```
ai-library-ollama/
├── backend/
│   ├── run.py                      # 启动入口
│   ├── seed_data.py                # 测试数据填充
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI 应用工厂、生命周期、路由挂载
│   │   ├── config.py               # 全局配置（环境变量）
│   │   ├── database/
│   │   │   ├── models.py           # SQLAlchemy ORM（6 张表）
│   │   │   ├── sqlite.py           # 异步引擎 + 会话管理
│   │   │   └── chroma.py           # ChromaDB 客户端 + 4 个 Collection
│   │   ├── routers/                # API 路由（chat/knowledge/books/regulations/admin）
│   │   ├── services/
│   │   │   ├── agent_service.py    # LangGraph ReAct Agent 编排 ★
│   │   │   ├── llm_service.py      # ChatOllama 流式封装
│   │   │   ├── embedding_service.py# bge-m3 嵌入封装
│   │   │   ├── reranker_service.py # bge-reranker-v2-m3 交叉编码器
│   │   │   ├── rag_service.py      # RAG 检索→重排→存储
│   │   │   └── document_service.py # PDF 解析 / 公众号爬取 / 分块
│   │   ├── tools/                  # 4 个工具（图书搜索/位置/规章/推荐）
│   │   └── utils/                  # SSE 格式化、文本分块
│   ├── data/                       # SQLite + ChromaDB 持久化目录
│   └── uploads/                    # PDF 上传目录
├── frontend/
│   └── src/
│       ├── views/                  # 5 个页面
│       │   ├── ChatView.vue        # 主对话界面
│       │   ├── KnowledgeManageView.vue  # 知识库管理后台
│       │   ├── BookSearchView.vue  # 图书检索
│       │   ├── RegulationView.vue  # 规章查询
│       │   └── AdminDashboard.vue  # 管理仪表盘
│       ├── components/             # 组件（chat/knowledge/books/common）
│       ├── stores/                 # Pinia 状态管理
│       └── api/                    # API 调用封装
└── .venv/                          # Python 虚拟环境
```

## 架构概览

```
浏览器 (Vue 3)
  │
  ├── SSE (text/event-stream)     ← 聊天消息（逐 token 流式）
  └── REST (JSON)                 ← 知识库/图书/规章/管理 CRUD
  │
FastAPI (Python)
  │
  ├── Chat Router → AgentService → LangGraph ReAct Agent
  │       │                           │
  │       │   create_react_agent()    ├── LLM (qwen3.5:4b)
  │       │   .astream_events(v2)     ├── Tools (4 个)
  │       │                           └── RAG (ChromaDB + bge-m3)
  │       │
  │       └── SSE 事件流 → token / tool_call / tool_result / done
  │
  ├── Knowledge Router → DocumentService → RAGService → ChromaDB
  ├── Book Router → SQLite (books + locations)
  └── Admin Router → SQLite (统计)
```

### LangGraph ReAct Agent 工作流

```
用户: "三体在哪里？"
  │
  ▼
LLM 思考 → 需要先搜索图书
  │
  ├── 🔧 search_books("三体") → 找到《三体》，作者刘慈欣，位于 1F-A区-A-01
  │
  ▼
LLM 再思考 → 用户还需要具体位置信息
  │
  ├── 🔧 get_book_location("三体") → 1F A区 A-01号书架（文学小说类）
  │
  ▼
LLM 生成回复 → "《三体》位于 1 楼 A 区 A-01 号书架..."
```

## SSE 流协议

聊天接口 `POST /api/v1/chat/messages` 返回 `text/event-stream`：

| 事件          | 含义         | 数据示例                                                       |
| ------------- | ------------ | -------------------------------------------------------------- |
| `metadata`    | 流开始       | `{"session_id": "...", "status": "processing"}`                |
| `tool_call`   | 工具开始执行 | `{"tool": "search_books", "args": "...", "status": "running"}` |
| `tool_result` | 工具执行完成 | `{"tool": "search_books", "content": "..."}`                   |
| `token`       | LLM 逐 token | `{"text": "《三体》位于..."}`                                  |
| `done`        | 流结束       | `{"full_response": "《三体》位于..."}`                         |
| `error`       | 错误         | `{"detail": "错误描述"}`                                       |

## API 端点

所有接口前缀 `/api/v1`，完整文档见 `http://127.0.0.1:8000/docs`。

| 方法   | 路径                                       | 说明               |
| ------ | ------------------------------------------ | ------------------ |
| GET    | `/health`                                  | 健康检查           |
| POST   | `/chat/sessions`                           | 创建会话           |
| GET    | `/chat/sessions`                           | 会话列表           |
| DELETE | `/chat/sessions/{id}`                      | 删除会话           |
| POST   | `/chat/messages`                           | 发送消息（SSE 流） |
| GET    | `/chat/sessions/{id}/messages`             | 消息历史           |
| GET    | `/knowledge?page=&size=&category=&source=` | 知识库列表         |
| POST   | `/knowledge`                               | 创建条目           |
| PUT    | `/knowledge/{id}`                          | 更新条目           |
| DELETE | `/knowledge/{id}`                          | 删除条目           |
| POST   | `/knowledge/upload-pdf`                    | 上传 PDF           |
| POST   | `/knowledge/import-wechat`                 | 导入公众号文章     |
| GET    | `/books/search?q=&category=`               | 图书搜索           |
| GET    | `/books/{id}`                              | 图书详情           |
| GET    | `/books/{id}/location`                     | 图书位置           |
| GET    | `/regulations/search?q=&category=`         | 规章搜索           |
| GET    | `/regulations/{id}`                        | 规章详情           |
| GET    | `/admin/stats`                             | 系统统计           |

## 配置

通过环境变量配置，`backend/app/config.py` 中定义：

| 变量                 | 默认值                    | 说明                 |
| -------------------- | ------------------------- | -------------------- |
| `OLLAMA_BASE_URL`    | `http://localhost:11434`  | Ollama 服务地址      |
| `CHAT_MODEL`         | `qwen3.5:4b`              | 对话模型名称         |
| `EMBEDDING_MODEL`    | `bge-m3`                  | 向量化模型名称       |
| `RERANKER_MODEL`     | `BAAI/bge-reranker-v2-m3` | 重排模型             |
| `RAG_TOP_K`          | 5                         | 初检返回数           |
| `RAG_RERANK_TOP_K`   | 3                         | 精排后返回数         |
| `DEFAULT_CHUNK_SIZE` | 500                       | 文本分块大小（字符） |

## 数据库

- **SQLite** — 6 张表：`locations`, `books`, `regulations`, `knowledge_entries`, `chat_sessions`, `chat_messages`
- **ChromaDB** — 4 个 Collection：`knowledge_entries`, `book_info`, `regulations`, `faq`

知识条目更新/删除时自动同步 ChromaDB 向量数据。

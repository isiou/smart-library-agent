# AI 图书馆智能系统

基于 Ollama 本地大模型的智能图书馆助手，支持图书检索、规章查询、个性化推荐和长期记忆。

## 技术栈

| 层       | 技术                                 |
| -------- | ------------------------------------ |
| 对话模型 | `qwen3.5:4b`（Ollama 本地）          |
| 向量化   | `bge-m3`（BAAI 多语言嵌入）          |
| 重排序   | `bge-reranker-v2-m3`（CrossEncoder） |
| 后端框架 | FastAPI + Uvicorn（Python async）    |
| LLM 编排 | LangChain + LangGraph（ReAct Agent） |
| 向量库   | ChromaDB（嵌入式持久化）             |
| 业务库   | SQLite + SQLAlchemy async（10 张表） |
| 认证     | JWT (HS256) + bcrypt                 |
| 前端框架 | Vue 3 + Vite + Pinia + Vue Router    |
| Python   | 3.12+                                |

## 快速启动

```bash
# 1. 拉取模型
ollama pull qwen3.5:4b
ollama pull bge-m3

# 2. 初始化
cd backend
python -m venv ../.venv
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
- **8 个工具**：偏好画像、图书搜索、位置查询、推荐、知识库 RAG、规章查询、偏好记忆、推荐反馈
- **SSE 流式输出**，实时展示 LLM 思考过程和工具调用
- **长期记忆**：跨会话持久化用户画像、偏好标签（带权重）、借阅历史
- **上下文开关**：可保留或刷新单会话内的对话历史

### 个性化推荐

- 结合院系/专业/借阅记录/偏好标签生成个性化推荐关键词
- 推荐结果可点击"感兴趣"/"不感兴趣"反馈
- 反馈自动更新长期记忆权重

### 知识库（管理员）

- 创建/编辑/删除条目，PDF 上传自动向量化，微信公众号文章导入
- 向量索引管理

### 图书检索 & 规章管理

- 多字段搜索（书名/作者/ISBN/分类）+ 物理位置
- 管理员可增删改规章制度

### 管理仪表盘（管理员）：系统统计概览

## 项目结构

```
ai-library-ollama/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI + lifespan
│   │   ├── config.py            # 配置常量
│   │   ├── database/            # models, sqlite, chroma
│   │   ├── routers/             # 8 个路由模块（29 个端点）
│   │   ├── services/            # Agent, RAG, Memory, Checkpoint...
│   │   │   └── executors/       # AgentExecutor ABC + 实现
│   │   ├── tools/               # 8 个 LangChain @tool
│   │   ├── schemas/             # Pydantic v2 模型
│   │   └── utils/               # Auth, Chunker, SSE
│   ├── seed_data.py
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── views/               # 6 个页面
│       ├── components/          # layout/chat/common/knowledge
│       ├── stores/              # 4 个 Pinia Store
│       ├── api/                 # 7 个 API 模块
│       └── router/              # 路由 + 守卫
├── CLAUDE.md                    # AI 助手指南
└── README.md
```

## API 端点一览

| 前缀                  | 端点数量 | 认证 | Admin  |
| --------------------- | -------- | ---- | ------ |
| `/api/v1/health`      | 1        | 否   | —      |
| `/api/v1/auth`        | 1        | 否   | —      |
| `/api/v1/chat`        | 6        | 是   | —      |
| `/api/v1/books`       | 3        | 是   | —      |
| `/api/v1/regulations` | 5        | 是   | CUD 需 |
| `/api/v1/knowledge`   | 8        | 是   | CUD 需 |
| `/api/v1/admin`       | 1        | 是   | 是     |
| `/api/v1/memory`      | 7        | 是   | —      |

Swagger 文档：`http://localhost:8000/docs`

## 环境变量

| 变量                 | 默认值                         | 说明                                      |
| -------------------- | ------------------------------ | ----------------------------------------- |
| `OLLAMA_BASE_URL`    | `http://localhost:11434`       | Ollama 服务地址                           |
| `CHAT_MODEL`         | `qwen3.5:4b`                   | LLM 对话模型                              |
| `EMBEDDING_MODEL`    | `bge-m3`                       | 嵌入模型                                  |
| `SECRET_KEY`         | (内置)                         | JWT 签名密钥（生产环境必须覆盖）          |
| `CORS_ORIGINS`       | `http://localhost:5173`        | 前端跨域来源                              |
| `DATABASE_URL`       | `sqlite+aiosqlite:///../data/` | 数据库连接（支持 PostgreSQL/MySQL 切换）  |
| `CHECKPOINT_BACKEND` | `sqlite`                       | Checkpoint 后端（`sqlite` 或 `postgres`） |
| `DEEPSEEK_MODEL`     | `deepseek-v4-flash`            | DeepSeek 文档精炼模型                     |
| `DEEPSEEK_BASE_URL`  | `https://api.deepseek.com`     | DeepSeek API 地址                         |
| `HF_ENDPOINT`        | `https://hf-mirror.com`        | HuggingFace 镜像站                        |
| `VITE_API_BASE_URL`  | `http://localhost:8000/api/v1` | 前端 API 地址                             |

## 权限矩阵

| 角色   | 可见页面                     | 权限                                      |
| ------ | ---------------------------- | ----------------------------------------- |
| 未登录 | 登录页                       | 仅登录                                    |
| 学生   | 智能对话、图书检索、规章查询 | 查看 + 对话                               |
| 管理员 | 全部 5 页                    | 全部操作（含知识库/规章增删改、系统统计） |

## 部署

校园内网部署请参阅 **[DEPLOY.md](DEPLOY.md)**，包含：

- 系统架构图（单机 / 分离 / 集群）
- 一键部署脚本（`deploy.ps1` / `deploy.sh`）
- Docker Compose 配置
- Nginx 反向代理配置
- systemd 服务配置
- 备份与故障排查

详细文档见 `backend/README.md`、`frontend/README.md` 和 `DEPLOY.md`。

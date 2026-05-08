# AI 图书馆智能系统 — 校园内网部署指南

## 概览

本文档面向校园网络管理员，涵盖从单机开发到多用户生产环境部署的完整流程。

## 系统架构

```
┌─────────────────────────────────────────────────────────┐
│                    校园内网 (LAN)                         │
│                                                           │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────┐ │
│  │  用户浏览器   │   │  用户浏览器   │   │  用户浏览器   │ │
│  │  (学生/教师)  │   │  (管理员)     │   │  (移动端)     │ │
│  └──────┬───────┘   └──────┬───────┘   └──────┬───────┘ │
│         │                  │                  │          │
│         └──────────────────┼──────────────────┘          │
│                            │                              │
│                   ┌────────▼────────┐                     │
│                   │   前端 (Nginx)   │  :5173 / :80       │
│                   │  Vue 静态文件    │                     │
│                   └────────┬────────┘                     │
│                            │ API 代理                      │
│                   ┌────────▼────────┐                     │
│                   │   后端 (FastAPI) │  :8000             │
│                   │   10 个工具      │                     │
│                   │   LangGraph      │                     │
│                   └───┬──────┬──────┘                     │
│                       │      │                            │
│              ┌────────▼──┐ ┌─▼──────────┐                 │
│              │  SQLite /   │ │  Ollama    │                 │
│              │  PostgreSQL │ │  (GPU 服务器)│ :11434       │
│              └────────────┘ └────┬───────┘                 │
│                                  │                         │
│                        ┌─────────▼──────────┐             │
│                        │ 模型文件             │             │
│                        │ qwen3.5 + bge-m3   │             │
│                        └────────────────────┘             │
│                                                           │
│  ┌──────────────┐   (可选)                                 │
│  │  SearXNG      │   :8080 — 联网搜索                      │
│  │  (Docker)     │                                         │
│  └──────────────┘                                         │
└─────────────────────────────────────────────────────────┘
```

## 硬件要求

| 部署规模 | CPU | 内存 | GPU (推荐) | 磁盘 |
|---------|-----|------|-----------|------|
| 开发测试 (单用户) | 4 核 | 8 GB | 无 (CPU 推理) | 20 GB |
| 小型 (10-50 人) | 8 核 | 16 GB | RTX 3060 12GB | 50 GB SSD |
| 中型 (50-200 人) | 16 核 | 32 GB | RTX 4090 24GB | 100 GB SSD |
| 大型 (200+ 人) | 32 核 | 64 GB | 双 GPU / A100 | 200 GB NVMe |

> **注意**: 如使用 CPU 推理，qwen3.5:4b 每次响应约 10-30 秒；GPU 推理约 2-5 秒。

## 快速部署 (所有平台)

### 方式一：一键脚本

**Linux**:
```bash
git clone <repo-url> /opt/ai-library
cd /opt/ai-library/backend
cp .env.example .env
# 编辑 .env，修改 SECRET_KEY
sudo bash deploy.sh prod
```

**Windows** (PowerShell 管理员):
```powershell
git clone <repo-url> D:\ai-library
cd D:\ai-library
# 复制并编辑 backend\.env，修改 SECRET_KEY
.\deploy.ps1 -Mode prod
```

### 方式二：手动部署

#### 1. 环境准备

```bash
# Linux — 安装 Ollama
curl -fsSL https://ollama.com/install.sh | sh

# Windows — 从 https://ollama.com 下载安装
```

#### 2. 拉取模型

```bash
# 轻量 (4B, ~3GB VRAM)
ollama pull qwen3.5:4b

# 推荐 (14B, ~10GB VRAM) — 如果 GPU 够用
ollama pull qwen3.5:14b

# 嵌入模型 (必须)
ollama pull bge-m3
```

#### 3. 后端部署

```bash
cd backend
python3 -m venv ../.venv
source ../.venv/bin/activate         # Linux
# ..\.venv\Scripts\Activate.ps1      # Windows

pip install -r requirements.txt

# 配置环境变量
export SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
export HOST=0.0.0.0
export PORT=8000

# 初始化数据库
python seed_data.py

# 启动 (开发模式)
python run.py

# 或 — 生产模式多 worker
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```

#### 4. 前端部署

**开发模式** (Vite 热更新):
```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0
```

**生产模式** (Nginx):
```bash
cd frontend
npm install
npm run build
# 将 dist/ 目录部署到 Nginx
# 配置 Nginx 反向代理 API 到后端 :8000
```

### 方式三：Docker Compose (推荐生产环境)

```yaml
# docker-compose.yml
version: '3.8'
services:
  backend:
    build: ./backend
    ports:
      - "8000:8000"
    environment:
      - SECRET_KEY=${SECRET_KEY}
      - DATABASE_URL=postgresql+asyncpg://...
      - OLLAMA_BASE_URL=http://ollama:11434
    volumes:
      - ./backend/data:/app/data
    depends_on:
      - postgres
      - ollama
    restart: unless-stopped

  frontend:
    build: ./frontend
    ports:
      - "80:80"
    depends_on:
      - backend
    restart: unless-stopped

  ollama:
    image: ollama/ollama:latest
    ports:
      - "11434:11434"
    volumes:
      - ollama_data:/root/.ollama
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
    restart: unless-stopped

  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: library_db
      POSTGRES_USER: library_user
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    volumes:
      - pgdata:/var/lib/postgresql/data
    restart: unless-stopped

  searxng:  # 可选 — 联网搜索
    image: searxng/searxng:latest
    ports:
      - "8080:8080"
    volumes:
      - ./searxng:/etc/searxng
    restart: unless-stopped

volumes:
  ollama_data:
  pgdata:
```

## 配置参考

### 环境变量完整列表

| 变量 | 默认值 | 生产环境建议 |
|------|--------|-------------|
| `SECRET_KEY` | (内置) | **必须修改** — `python -c "import secrets; print(secrets.token_hex(32))"` |
| `HOST` | `127.0.0.1` | `0.0.0.0` (允许内网访问) |
| `PORT` | `8000` | `8000` |
| `DATABASE_URL` | `sqlite+aiosqlite:///...` | 多用户推荐 PostgreSQL |
| `CHECKPOINT_BACKEND` | `sqlite` | 多用户推荐 `postgres` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | 可以是其他 GPU 服务器地址 |
| `CHAT_MODEL` | `qwen3.5:4b` | 根据 GPU 选择: `qwen3.5:14b` 或 `qwen3.5:32b` |
| `EMBEDDING_MODEL` | `bge-m3` | 不变 |
| `LLM_TEMPERATURE` | `0.7` | `0.3` (更确定) ~ `1.0` (更随机) |
| `CORS_ORIGINS` | `http://localhost:5173` | 前端实际地址，用逗号分隔多个 |
| `SEARXNG_BASE_URL` | 不设置 | `http://localhost:8080` (部署 SearXNG 后) |
| `RELOAD` | `false` | 生产环境保持 `false` |
| `MAX_UPLOAD_SIZE_MB` | `50` | 按需调整 |
| `WORKERS` | `4` | 通常设为 CPU 核心数 × 2 |

### Nginx 反向代理配置

```nginx
server {
    listen 80;
    server_name library.campus.edu.cn;  # 替换为实际域名或 IP

    # 前端静态文件
    root /opt/ai-library/frontend/dist;
    index index.html;

    # API 代理到后端
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

        # SSE 长连接支持
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 300s;
    }

    # 前端 SPA 路由回退
    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

## 部署场景

### 场景 A: 单机部署 (最简单)

```
一台服务器运行所有服务
├── Ollama (CPU 或 GPU)
├── FastAPI 后端 (1-2 workers)
├── SQLite 数据库
└── Nginx 前端
```

适合: 小型图书馆 (< 50 并发)

### 场景 B: 前后端分离

```
服务器 A (GPU)         服务器 B
├── Ollama              ├── FastAPI 后端 (4 workers)
└── 模型文件            ├── PostgreSQL
                        ├── Nginx 前端
                        └── SearXNG (可选)
```

适合: 中型图书馆 (50-200 并发)

### 场景 C: 高可用集群

```
负载均衡 (Nginx/HAProxy)
    ├── FastAPI 实例 1
    ├── FastAPI 实例 2
    └── FastAPI 实例 3

PostgreSQL 主从复制
Ollama 负载均衡 (多 GPU)
共享存储 (NFS)
```

适合: 大型图书馆 (> 200 并发)

## 验证部署

```bash
# 健康检查
curl http://服务器IP:8000/api/v1/health
# 预期: {"status":"ok","service":"AI Library System","version":"0.1.0"}

# 登录测试
curl -X POST http://服务器IP:8000/api/v1/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin&password=123456"
# 预期: {"access_token":"...","token_type":"bearer","user":{...}}

# 工具注册检查
curl http://服务器IP:8000/docs  # Swagger 文档
```

## 运维

### 日常管理

```bash
# 查看 Ollama 模型状态
ollama list

# 查看后端日志
journalctl -u ai-library -f    # systemd
# 或 tail -f /var/log/ai-library/app.log

# 重启服务
sudo systemctl restart ai-library
```

### systemd 服务文件

```ini
# /etc/systemd/system/ai-library.service
[Unit]
Description=AI Library Backend
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/ai-library/backend
EnvironmentFile=/opt/ai-library/backend/.env
ExecStart=/opt/ai-library/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### 备份

```bash
# 数据库备份 (SQLite)
cp backend/data/library.db "backup/library_$(date +%Y%m%d).db"
cp backend/data/checkpoints.db "backup/checkpoints_$(date +%Y%m%d).db"

# ChromaDB 备份
cp -r backend/data/chroma_db "backup/chroma_$(date +%Y%m%d)/"

# 上传文件备份
cp -r backend/uploads "backup/uploads_$(date +%Y%m%d)/"
```

## 故障排查

| 症状 | 可能原因 | 解决 |
|------|---------|------|
| 聊天无响应 | Ollama 未启动 | `ollama serve` 或检查 systemd 服务 |
| 搜索结果少 | 嵌入模型未拉取 | `ollama pull bge-m3` |
| SSE 流中断 | Nginx 超时 | 增加 `proxy_read_timeout` |
| 内存不足 | 模型太大 | 换用 `qwen3.5:4b` 或增加 swap |
| 数据库锁 | SQLite 多写冲突 | 迁移到 PostgreSQL |
| JWT 过期 | Token 7天失效 | 重新登录获取新 token |

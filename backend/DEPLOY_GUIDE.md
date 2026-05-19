# FastAPI 后端生产部署指南

本指南描述了如何配置并将您的 FastAPI 后端部署到生产环境。

## 0. 安装必需的跨环境与生产依赖

确保您的虚拟环境已经安装了运行生产环境相关的包（本项目默认未自带 python-dotenv 和部分 gunicorn 依赖，如果您直接通过 `run.py` 启动且未使用 dotenv 请安装它）：

```bash
cd backend
# 激活您的虚拟环境
pip install python-dotenv gunicorn uvicorn
```

## 1. 集中管理环境配置 (.env)

我们将所有零散的 `os.getenv` 参数集中到了环境变量管理中，您可以在 `backend/` 目录下复制示范文件来创建您生产环境使用的配置：

```bash
cp .env.example .env
```

**关键配置说明 (.env)**：

- `HOST=0.0.0.0`：生产环境让服务器绑定公网或局域网 IP。
- `PORT=8000`：您可以保留默认值使用 `8000`，这会与 Nginx 的 `proxy_pass http://127.0.0.1:8000;` 呼应。
- `RELOAD=0`：**非常重要！** 在生产环境必须关闭 RELOAD，提升性能避免重复载入。
- `DATABASE_URL`：如果您的数据量剧增，在此修改切换为 PostgreSQL (`postgresql+asyncpg://...`)。
- `SECRET_KEY`：请务必替换为您随机生成的 JWT 加密密钥，以免产生安全风险（可使用 `openssl rand -hex 32` 生成）。

## 2. 数据库迁移与初始化

一旦 `.env` 配置完毕，使用以下命令检查并自动建表：

```bash
# 进入 backend 目录
python run.py --init-db
# 或者如果您需要假数据填充
python seed_data.py
```

## 3. 使用 Gunicorn+Uvicorn 启动生产级服务器 (Linux)

在开发时我们由于简便使用了 `python run.py` （内置的 `uvicorn.run()`），但在生产环境中建议使用 `Gunicorn` 来管理子进程工作流：

```bash
cd backend

# 使用 4 个 worker 进程响应请求
gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker -b 127.0.0.1:8000
```

### (可选) 使用 Systemd 创建守护进程服务

创建 `/etc/systemd/system/ai-backend.service`:

```ini
[Unit]
Description=AI Library FastAPI Backend
After=network.target

[Service]
User=your_linux_user
Group=www-data
WorkingDirectory=/var/www/ai-library/backend
# 确保指向你的虚拟环境可执行文件
Environment="PATH=/var/www/ai-library/.venv/bin"
# 这里也可以通过读取 .env 文件的形式
ExecStart=/var/www/ai-library/.venv/bin/gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker -b 127.0.0.1:8000
Restart=always

[Install]
WantedBy=multi-user.target
```

应用并启动：

```bash
sudo systemctl daemon-reload
sudo systemctl start ai-backend
sudo systemctl enable ai-backend
```

### 在 Windows 下启动生产服务器

由于 `Gunicorn` 仅支持 UNIX/Linux 系统（其底层依赖 `fcntl` 模块，在 Windows 上强行安装会报错），在 Windows 环境中请直接使用 `uvicorn` 并开启多工作进程（workers）：

```bash
cd backend

# 使用 4 个 worker 进程响应请求 (Windows 生产环境推荐)
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4
```

> **提示**：如果希望在 Windows 后台保持运行或者开机自启，推荐使用 [NSSM (Non-Sucking Service Manager)](http://nssm.cc/) 将该命令注册为 Windows 系统服务。

## 4. 日志处理 (Log)

在 `backend/log/` 目录下会自动生成应用的日志记录。定期使用 `logrotate` 来裁剪，或者对挂在后台的进程使用 `journalctl -u ai-backend -f` 随时追踪。

## 5. 补充环境与 Nginx 整合

后端的部署请与项目根目录下的 `nginx.conf.example` 整合。只需确保本指南中 Gunicorn 的端口与配置在 Nginx 反向代理配置 `proxy_pass http://127.0.0.1:8000` 相同即可联通前后端。

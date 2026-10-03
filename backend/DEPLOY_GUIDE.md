# FastAPI 后端生产部署指南

本指南描述如何把后端配置并运行在生产环境。后端是一个标准的 Uvicorn 进程
（由 `run.py` 启动），数据全部落在本地磁盘，无需额外数据库服务。

## 0. 依赖安装

虚拟环境位于 **`backend/.venv`**（不在项目根目录）。`requirements.txt` 已经包含
运行所需的全部直接依赖，其中 **`python-dotenv` 是固定依赖**，`app/config.py` 会用它自动加载
`backend/.env` —— 因此**不需要**额外手动安装 dotenv。

```bash
cd backend

python -m venv .venv                                             # 首次创建
.venv/Scripts/python.exe -m pip install -r requirements.txt      # Windows
.venv/bin/pip install -r requirements.txt                        # Linux/macOS
```

> 生产环境**不需要**安装 `gunicorn`：它不在 `requirements.txt` 中，本项目也不使用它。
> 后端始终通过 `run.py` 以 Uvicorn 单进程方式运行，详见第 3 节。

## 1. 集中管理环境配置（.env）

所有配置项集中在 `backend/.env`（由 `python-dotenv` 在 `app/config.py` 中加载，
同名环境变量优先级高于文件内容）。先复制示范文件：

```bash
cd backend
cp .env.example .env
```

**关键配置说明**：

- `HOST=0.0.0.0`：直接对外/局域网暴露时使用；若置于 Nginx 之后，保持 `127.0.0.1`。
- `PORT=8000`：与 Nginx 的 `proxy_pass http://127.0.0.1:8000;` 保持一致。
- `RELOAD=False`：**生产环境必须关闭**热重载（`.env.example` 中为 `True`，仅供开发）。
- `SECRET_KEY`：JWT 签名密钥。留空时会自动生成并持久化到 `data/.secret_key` 并打印告警；
  生产环境请显式设置，例如用 `python -c "import secrets; print(secrets.token_hex(32))"` 生成。
- `DATABASE_URL`：**仅支持 SQLite**。留空使用默认库 `backend/data/library.db`；
  若填写非 `sqlite+aiosqlite://` 的取值，应用会在导入配置阶段直接报错退出（设计如此）。
- `LLM_PROVIDER` / `DEEPSEEK_API_KEY`：默认 `LLM_PROVIDER=deepseek`，需要有效的
  `DEEPSEEK_API_KEY`；缺失时首次对话请求会快速失败并给出提示。完全离线可改为
  `LLM_PROVIDER=ollama`。

## 2. 数据库初始化

表结构在应用启动时自动创建。如需写入示例数据（默认账号、测试图书、规章制度等）：

```bash
cd backend
.venv/Scripts/python.exe seed_data.py     # Windows
.venv/bin/python seed_data.py             # Linux/macOS
```

该脚本在数据库非空时会提示并跳过；向量化步骤在 Ollama 不可用时会告警并跳过，
不影响关系库数据写入。

## 2.1 导入图书馆开放数据（可选，但决定数据真实性）

大赛附件提供 9 份数据集（约 410 万行）。**不导入也能跑**，但馆藏只有 22 册示例书，
特藏与馆藏分析页面将是空的。

```bash
cd backend
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset all
```

| 数据集       | 产出                                | 实测规模                   |
| ------------ | ----------------------------------- | -------------------------- |
| `scholars`   | 特藏「红树学人档案」+ 知识图谱      | 10,417 条 + 约 40 万条关系 |
| `books`      | 真实馆藏目录                        | 453,233 册                 |
| `borrowings` | 分类级借阅需求洞察                  | 6 条洞察                   |

- 原始数据放 `lib-data/`（约 107 MB，已 gitignore），**不要提交**。
- 导入后 `library.db` 约 **395 MB**，请据此规划磁盘与备份。
- 单次 `books` 导入约 **160 秒**，期间 CPU 与磁盘占用较高。
- 导入是**幂等**的（学者按规范化姓名为外部键，馆藏按 `marc_no`），可安全重跑。
- 需要 `openpyxl` 读 `.xlsx`，已在 `requirements.txt` 中。

> **数据边界（务必如实告知使用者）**：读者标识是匿名化占位值（56,817 行只有 5,183 个唯一 ID，
> 78.1% 对应多个院系），所以个性化、兴趣图谱、生命周期**无法用这份数据验证**。
> 借阅数据与馆藏目录的索书号交集仅 0.8%，采购缺口只能做**分类级**结论。

## 2.2 SQLite 生产注意事项

连接层已经设好以下 PRAGMA（逐连接、在 `app/database/session.py` 的 connect 监听器中），
**部署时不要绕过它们**：

| PRAGMA | 作用 |
| ------ | ---- |
| `foreign_keys=ON` | SQLite 默认不强制外键，必须逐连接开启 |
| `temp_store=MEMORY` | 缺了它，大表 `GROUP BY` 或大批量插入会报 `unable to open database file`（本环境禁用系统临时目录，错误信息指向数据库文件但实际原因在临时存储） |
| `journal_mode=WAL` | **默认 rollback-journal 模式下，一个写者会阻塞所有读者** —— 一次重写库就能让登录等只读请求一起失败 |
| `busy_timeout=15000` | 等锁 15 秒而非默认 5 秒 |
| `synchronous=NORMAL` | WAL 的推荐搭配 |

WAL 会在数据库旁生成 `library.db-wal` 与 `library.db-shm`：

- **备份时必须一起复制**，或先执行 `PRAGMA wal_checkpoint(TRUNCATE)`，
  否则备份可能缺少尚未合并的最新事务。
- 直接把 `library.db` 单文件拷走是**不安全**的。

### 模型缓存预下载（强烈建议）

生产环境不要在首次请求时才下载模型 —— 重排模型约 **2.2 GB**：

```bash
cd backend
.venv/Scripts/python.exe pull_models.py            # 嵌入 + 重排
ollama pull bge-m3                                 # 嵌入模型（必需）
```

> **`HF_HOME` 必须由 `app/config.py` 设置，不要挪到 `reranker_service.py`。**
> `huggingface_hub` 在**自身 import 时**就把缓存路径固化成模块常量，之后再设环境变量完全无效。
> 若日志里的路径出现 `C:\Users\<你>\.cache\huggingface`，说明它落到了全局目录
> （部分 Windows 上该目录不可写，会报 `WinError 5` 并静默降级为按向量分数排序）。
> 默认值 `backend/data/hf_cache` 是对的，前提是它在 `config.py` 里设置。

## 3. 启动生产服务器

### Linux / macOS

```bash
cd backend
.venv/bin/python run.py
```

`run.py` 读取 `HOST` / `PORT` / `RELOAD` 并调用 `uvicorn.Server(...)`，
同时把日志写入 `backend/log/backend.log`（10MB 轮转，保留 5 份）。

> **保持单进程。** 不要使用 `--workers N` 启动多个进程：关系库是 SQLite（单写者，
> 连接池为 `NullPool`），向量库是本地嵌入式 ChromaDB，多进程同时读写同一份
> `backend/data/` 目录会互相争用。并发压力大时请优先把 Ollama/重排模型迁到独立机器，
> 而不是增加 worker 数量。

### Windows

Windows 同样直接运行 `run.py`：

```powershell
cd backend
.venv\Scripts\python.exe run.py
```

如需后台常驻或开机自启，推荐用 [NSSM](https://nssm.cc/) 将
`.venv\Scripts\python.exe run.py`（工作目录设为 `backend`）注册为 Windows 服务。

## 4. （可选）Systemd 守护进程

创建 `/etc/systemd/system/ai-backend.service`：

```ini
[Unit]
Description=AI Library FastAPI Backend
After=network.target

[Service]
User=your_linux_user
Group=www-data
WorkingDirectory=/var/www/ai-library/backend
EnvironmentFile=/var/www/ai-library/backend/.env
ExecStart=/var/www/ai-library/backend/.venv/bin/python run.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

应用并启动：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ai-backend
journalctl -u ai-backend -f
```

## 5. 日志

`run.py` 会把 Uvicorn 及应用日志写入 `backend/log/backend.log`，使用
`RotatingFileHandler`（单文件 10MB，保留 5 份），因此通常无需再用 `logrotate`
按大小裁剪。使用 systemd 时可通过 `journalctl -u ai-backend -f` 实时跟踪，
或直接 `tail -f backend/log/backend.log`。

## 6. 与 Nginx 整合

反向代理示例配置位于 **`frontend/nginx.example.conf`**（项目根目录下没有
`nginx.conf.example`）。它已经包含：

- 前端静态站点与 Vue Router history 回退（`try_files $uri $uri/ /index.html;`）
- `location /api/` → `proxy_pass http://127.0.0.1:8000;`
- SSE 所需设置：`proxy_buffering off;`、`proxy_cache off;`、`chunked_transfer_encoding off;`
  以及较长的 `proxy_read_timeout` / `proxy_send_timeout`

只要后端监听的端口与 `proxy_pass` 一致（默认 `8000`），前后端即可联通。

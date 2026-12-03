# AI 图书馆智能系统 — 公网启动运维手册（frp + 本地 nginx）

> **文档定位**：本文是本次公网部署的**操作 Runbook**，记录实际拓扑、启动/停止顺序、验证命令与排障要点。
> 通用的环境变量、安装、数据初始化、备份等事实以 [`DEPLOY.md`](DEPLOY.md) 为**唯一正典**，本文不重复，仅引用。
> 适用对象：在本机（Windows）运行服务、通过 frp 隧道把服务暴露到公网 `114.55.108.94` 的场景。

---

## 1. 架构与数据流

公网只开放 **80** 端口，frp 控制连接走 WebSocket 复用 80，隧道数据落到服务端本地 18080，再由服务端 nginx 二次反代到公网。

```
浏览器 / 公网用户
   │  http://114.55.108.94:80
   ▼
[服务端 nginx]  Debian 13 · systemd "nginx"
   ├─ location = /~!frp   ──WebSocket──▶ 127.0.0.1:7000  [frps]  ← 控制通道（建隧道）
   └─ location / 、/api/  ─────────────▶ 127.0.0.1:18080 [frps 代理端口]
                                                │ frp 加密隧道 (TLS + token)
                                                ▼
                                         [本地 frpc]  C:/frp
                                                │ 127.0.0.1:8080
                                                ▼
                                         [本地 nginx] C:/nginx
                                                ├─ /            → 前端静态 dist/
                                                ├─ /api/        → 127.0.0.1:8000（SSE 不缓冲）
                                                └─ /api/v1/speech/tts → 127.0.0.1:8000（WebSocket）
                                                       │
                                                       ▼
                                                [后端 FastAPI] 127.0.0.1:8000
```

**关键点**：浏览器只看到同源的 `http://114.55.108.94`，`/api` 由两级 nginx 逐层反代到后端，因此 `VITE_API_BASE_URL` 必须保持相对路径 `/api/v1`（见 `DEPLOY.md §Nginx 反向代理`）。

### 端口一览

| 端口  | 监听方       | 绑定地址    | 用途                                           |
| ----- | ------------ | ----------- | ---------------------------------------------- |
| 80    | 服务端 nginx | `0.0.0.0`   | 公网唯一入口；WebSocket 复用 frp 控制通道      |
| 7000  | frps         | `127.0.0.1` | frp 控制面（经 80 的 `/~!frp` WebSocket 进入） |
| 18080 | frps         | `127.0.0.1` | frp 数据面代理端口（服务端 nginx 反代目标）    |
| 8080  | 本地 nginx   | `127.0.0.1` | frpc 的 localPort；本地静态 + API 入口         |
| 8000  | 后端 FastAPI | `127.0.0.1` | 业务 API / SSE / TTS WebSocket                 |
| 11434 | Ollama       | `127.0.0.1` | 嵌入模型 `bge-m3` / 重排模型（本地依赖）       |

---

## 2. 组件清单与生命周期

| 组件         | 位置             | 程序 / 配置                                                          | 生命周期                                    |
| ------------ | ---------------- | -------------------------------------------------------------------- | ------------------------------------------- |
| frps         | 服务端 Debian 13 | `/opt/frp/frps` · `/etc/frp/frps.toml`                               | **systemd `frps.service`，常驻、开机自启**  |
| 服务端 nginx | 服务端 Debian 13 | `/usr/sbin/nginx` · `/etc/nginx/sites-available/ai-library-frp.conf` | **systemd `nginx.service`，常驻、开机自启** |
| 后端         | 本机 Windows     | `backend/.venv/Scripts/python.exe run.py`                            | 手动启动（会话托管进程，见 §7）             |
| 本地 nginx   | 本机 Windows     | `C:/nginx/nginx.exe` · `C:/nginx/conf/nginx.conf`                    | 手动启动（会话托管进程，见 §7）             |
| 本地 frpc    | 本机 Windows     | `C:/frp/frpc.exe` · `C:/frp/frpc.toml`                               | 手动启动（会话托管进程，见 §7）             |
| Ollama       | 本机 Windows     | 开机启动项 `Ollama.lnk`                                              | 已自启                                      |

**结论**：服务端两侧（frps + nginx）已 systemd 托管，长期在线；**每次重建会话或重启本机，需要重新启动本机的后端、nginx、frpc 三个进程**（§4）。

---

## 3. 前置条件

| 项                  | 要求 / 实测值                                                                                      |
| ------------------- | -------------------------------------------------------------------------------------------------- |
| Python（后端 venv） | 3.12+，实测 `3.14.7`；路径 `backend/.venv/Scripts/python.exe`                                      |
| Node / npm          | Node `v22.22.2` / npm `10.9.7`（Vite 8 要求 Node ≥ 20.19）                                         |
| frp                 | 两端均为 `0.71.1`（版本必须匹配）                                                                  |
| Ollama              | 必需，提供 `bge-m3` 嵌入模型；对话走 DeepSeek 时无需本地对话模型                                   |
| DeepSeek            | `backend/.env` 已配置 `DEEPSEEK_API_KEY`、`LLM_PROVIDER=deepseek`、`DEEPSEEK_MODEL=deepseek-flash` |
| 前端产物            | `frontend/dist/` 已构建（改过前端须重新 `npm run build`）                                          |
| 服务端              | root SSH 可达；`frps.service` / `nginx.service` 均 active（由用户提供 root 凭据）                  |

本机 `backend/.env` 关键项（与反代强相关，勿改）：

```dotenv
HOST=127.0.0.1
PORT=8000
TRUSTED_PROXY_IPS=127.0.0.1        # 反代同机必设，否则游客限流桶会全站共用
ALLOW_INSECURE_DEPLOYMENT=false
LLM_PROVIDER=deepseek
CORS_ORIGINS=http://114.55.108.94,http://127.0.0.1:8080
```

---

## 4. 完整启动流程（从本机零开始）

> 按顺序执行。所有命令使用 Git Bash；路径按实际环境给出。

### Step 0 — 前置自检

```bash
# 后端环境健康
curl -s http://127.0.0.1:8000/api/v1/health   # 期望 {"status":"ok",...}
# 若未启动 → 执行 Step 1

# 前端产物存在
ls D:/03_Workspace/ai-library-ollama/frontend/dist/index.html

# 服务端两个服务在线（SSH 登录后）
systemctl is-active frps nginx                 # 期望两行 active
ss -tlnp | grep -E ':80 |:7000 '               # 80/7000 已监听
```

### Step 1 — 启动后端（监听 127.0.0.1:8000）

```bash
cd D:/03_Workspace/ai-library-ollama/backend
.venv/Scripts/python.exe run.py
```

- 启动日志应打印 `Chat provider: DeepSeek (deepseek-flash, ...)`。
- 若端口被占用：`netstat -ano | grep :8000` 找到 PID 后先停止旧进程。
- 完整安装/初始化（首次部署）见 `DEPLOY.md §1~§4`。

### Step 2 — 启动本地 nginx（监听 127.0.0.1:8080）

```bash
# 2a. 校验配置（首次部署须先建临时目录，否则报 CreateDirectory 失败）
mkdir -p /c/nginx/temp/{client_body_temp,proxy_temp,fastcgi_temp,uwsgi_temp,scgi_temp}
cd /c/nginx && ./nginx.exe -t -p /c/nginx/ -c /c/nginx/conf/nginx.conf
# 期望：syntax is ok / test is successful

# 2b. 前台常驻启动（见下方说明）
cd /c/nginx && ./nginx.exe -p /c/nginx/ -c /c/nginx/conf/nginx.conf -g 'daemon off;'
```

> **为什么用 `-g 'daemon off;'`**：nginx 默认的 daemon 模式会让主进程 fork 后退出，在受管/沙箱环境里后台子进程会被回收，表现为「进程起一下就没了、8080 不监听」。前台模式由调用方作为常驻任务持有，稳定。普通桌面直接双击场景可用 `start nginx`，但需自行保证常驻。

校验：

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/                 # 200
curl -s http://127.0.0.1:8080/api/v1/health                                    # {"status":"ok",...}
```

### Step 3 — 启动本地 frpc（建立隧道）

```bash
cd /c/frp && ./frpc.exe -c /c/frp/frpc.toml
```

前台常驻运行。日志写入 `C:/frp/frpc.log`，出现以下三行即隧道建立成功：

```
login to server success, get run id [...]
proxy added: [ai-library-web]
[ai-library-web] start proxy success
```

### Step 4 — 确认服务端已就绪（通常无需操作）

若服务端异常，SSH 登录后用 systemd 恢复：

```bash
systemctl status frps nginx        # 查看状态
systemctl restart frps             # 重启 frp 服务端
systemctl restart nginx            # 重启服务端 nginx
journalctl -u frps -n 30 --no-pager # 查看隧道日志
```

### Step 5 — 端到端验证

见 §5。全部通过后即完成启动。

---

## 5. 验证清单

按顺序执行，期望结果如下：

| #   | 检查项           | 命令                                                                               | 期望                                |
| --- | ---------------- | ---------------------------------------------------------------------------------- | ----------------------------------- |
| 1   | 后端直连         | `curl -s http://127.0.0.1:8000/api/v1/health`                                      | `{"status":"ok",...}`               |
| 2   | 本地 nginx 静态  | `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8080/`                    | `200`                               |
| 3   | 本地 nginx API   | `curl -s http://127.0.0.1:8080/api/v1/health`                                      | `{"status":"ok",...}`               |
| 4   | 隧道已注册       | `tail -5 /c/frp/frpc.log`                                                          | `start proxy success`               |
| 5   | 服务端代理端口   | `ss -tlnp \| grep 18080`（服务端）                                                 | `127.0.0.1:18080` LISTEN，进程 frps |
| 6   | **公网首页**     | `curl -s -o /dev/null -w "%{http_code}" http://114.55.108.94/`                     | `200`                               |
| 7   | **公网静态资源** | `curl -s -o /dev/null -w "%{http_code}" http://114.55.108.94/assets/<实际hash>.js` | `200`                               |
| 8   | **公网 API**     | `curl -s http://114.55.108.94/api/v1/health`                                       | `{"status":"ok",...}`               |
| 9   | frps 侧看到连接  | `journalctl -u frps -n 20 --no-pager`（服务端）                                    | `get a user connection`             |

浏览器最终验收：打开 <http://114.55.108.94>，用演示账号登录，问一个政策问题（如「图书超期怎么罚款」）——应**流式输出**，回答下方出现「参考 N 条来源」；再点朗读验证 TTS 有声。

> 静态资源文件名带内容 hash，从 `frontend/dist/index.html` 里取实际的 `src="/assets/..."`。

---

## 6. 停止服务

按隧道依赖的**逆序**停止，避免服务端出现半开连接告警：

```bash
# 1) 停止 frpc（Ctrl+C 结束前台任务，或按 PID）
taskkill /PID <frpc_pid> /F

# 2) 停止本地 nginx
cd /c/nginx && ./nginx.exe -p /c/nginx/ -c /c/nginx/conf/nginx.conf -s stop

# 3) 停止后端（Ctrl+C 结束前台任务）
```

服务端 frps / nginx **不要停**（systemd 托管，供其他会话复用）。

---

## 7. 开机自启与持久性（重要）

**当前状态**：本机三个进程（后端 / 本地 nginx / frpc）均为会话前台任务，**会话结束或本机重启后会退出**；服务端两个服务 systemd 常驻不受影响。本机 Startup 目录目前只有 `Ollama.lnk`。

**约束**：本机安全策略把 `schtasks.exe`、`sc.exe` 列入黑名单，无法通过命令行创建计划任务或 Windows 服务。可选方案：

| 方案                         | 做法                                                                                 | 优点                    | 代价                           |
| ---------------------------- | ------------------------------------------------------------------------------------ | ----------------------- | ------------------------------ |
| A. Startup 脚本（推荐·最轻） | 放一个 `.bat` 到 `shell:Startup`，用 `start ""` 分别拉起三进程；nginx 用 daemon 模式 | 无需额外软件，登录即起  | 仅登录时触发；需保证弹窗不阻塞 |
| B. 服务封装（NSSM / WinSW）  | 把三进程注册为 Windows 服务                                                          | 真·开机自启、崩溃自拉起 | 需引入第三方工具并配置         |
| C. 服务端托管                | 把后端也部署到服务端，本机只留隧道或全部上云                                         | 摆脱本机常驻            | 迁移成本，需重建数据/环境      |

**方案 A 的启动脚本示例**（保存为 `shell:Startup` 目录下的 `ai-library-start.bat`）：

```bat
@echo off
cd /d D:\03_Workspace\ai-library-ollama\backend
start "ai-backend" /MIN .venv\Scripts\python.exe run.py
cd /d C:\nginx
start "ai-nginx" /MIN nginx.exe -p C:\nginx\ -c C:\nginx\conf\nginx.conf
cd /d C:\frp
start "ai-frpc" /MIN frpc.exe -c C:\frp\frpc.toml
```

> 采用方案 A 时，nginx 改回默认 daemon 模式（脚本里不带 `daemon off`），由 `start /MIN` 降低窗口干扰。
> 采用哪种方案需你确认；确认后我可直接落地脚本或配置。

---

## 8. 配置文件参考（当前生效版本）

### 8.1 服务端 `/etc/frp/frps.toml`

```toml
bindAddr = "127.0.0.1"
bindPort = 7000
auth.method = "token"
auth.token = "<与 frpc 一致的共享密钥，见 /etc/frp/frps.toml>"
transport.tls.force = true
proxyBindAddr = "127.0.0.1"
allowPorts = [{ start = 18080, end = 18080 }]
log.to = "console"
log.level = "info"
```

### 8.2 服务端 `/etc/nginx/sites-available/ai-library-frp.conf`（要点）

```nginx
map $http_upgrade $connection_upgrade { default upgrade; '' close; }
server {
    listen 80 default_server;
    client_max_body_size 60m;
    location = /~!frp {                 # frp 控制通道：WebSocket 转到 7000
        proxy_pass http://127.0.0.1:7000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
    location /api/ {                    # API/SSE：不缓冲
        proxy_pass http://127.0.0.1:18080;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
    location / {                        # 静态：正常缓冲更快
        proxy_pass http://127.0.0.1:18080;
        proxy_buffering on;
    }
}
```

### 8.3 本地 `C:/frp/frpc.toml`

```toml
serverAddr = "114.55.108.94"
serverPort = 80
auth.method = "token"
auth.token = "<与 frps 一致的共享密钥，见 C:/frp/frpc.toml>"
transport.protocol = "websocket"
transport.tls.enable = true
log.to = "C:/frp/frpc.log"
log.level = "info"
log.maxDays = 7

[[proxies]]
name = "ai-library-web"
type = "tcp"
localIP = "127.0.0.1"
localPort = 8080
remotePort = 18080
```

> token 为两端共享密钥，已从本文省略，以磁盘上的实际配置为准；生产环境务必轮换并限制文件权限。

### 8.4 本地 `C:/nginx/conf/nginx.conf`（要点）

- `listen 127.0.0.1:8080`；`root D:/03_Workspace/ai-library-ollama/frontend/dist`
- `/assets/` 长期缓存、`/index.html` no-cache、`/` history 回落
- `location /api/v1/speech/tts`：转发 `Upgrade`/`Connection: upgrade`（本次新增，详见 §9）
- `location /api/`：`proxy_pass http://127.0.0.1:8000`，SSE 关闭缓冲、超时 3600s
- `client_max_body_size 60m`；上传链路各上限的联动契约见 `DEPLOY.md §Nginx 反向代理`
- 需在 `C:/nginx/temp/` 下预建 5 个 `*_temp` 目录（首次部署）
- 备份：`C:/nginx/conf/nginx.conf.bak.20261120-120430`

---

## 9. 故障排查（含静默失败模式）

这些故障**不会报明显错误**，按现象定位：

| 现象                                        | 根因                                                                                                                         | 处置                                                        |
| ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| 点朗读没有任何声音、日志无 TTS 错误         | 本地 nginx 缺 `/api/v1/speech/tts` 的 `Upgrade`/`Connection` 转发；`/api/` 的 `Connection ""` 删掉了 Upgrade，握手拿不到 101 | 确认 §8.4 的 TTS location 存在，`nginx -t` 后 reload/重启   |
| 流式回答一次性吐出、不逐字显示              | 两级 nginx 任一处 `proxy_buffering off` 缺失                                                                                 | 检查服务端 `/api/` 与本地 `/api/` 均关闭缓冲                |
| 公网首页打不开，`811/18080` 未监听          | frpc 未连上或 token 不匹配                                                                                                   | 看 `C:/frp/frpc.log` 的 `login ... success`；核对两端 token |
| 游客额度像全站额度、限流异常                | 后端缺 `TRUSTED_PROXY_IPS=127.0.0.1`，限流看到的是代理 IP                                                                    | 确认 `.env` 该项后重启后端                                  |
| 大附件/录音转写失败、413 且前端只报笼统失败 | nginx `client_max_body_size` 过小（默认 1 MB），413 返回 HTML 前端解析不到 detail                                            | 确认 `60m`，并核对后端四个上传上限联动（`DEPLOY.md`）       |
| 改了前端但公网还是旧页面                    | `frontend/dist` 未重建、或 `/assets/` 长效缓存                                                                               | `npm run build` 后强刷；必要时清 CDN/浏览器缓存             |
| nginx 起一下就退出、8080 不监听             | daemon 子进程被回收                                                                                                          | 用 `-g 'daemon off;'` 前台常驻（§4 Step 2）                 |
| 上传 PDF 后知识库无内容                     | Ollama 未起或 `bge-m3` 未拉取                                                                                                | `ollama list` 确认模型；见 `DEPLOY.md §3`                   |

分层定位顺序（自下而上）：**后端直连 8000 → 本地 nginx 8080 → 隧道/服务端 18080 → 公网 80**。先确认底层正常，再往上层查。

---

## 10. 安全边界

- 当前公网为 **HTTP 明文**，管理员仍为演示账号 `admin / 123456`。`DEPLOY.md` 明确：此配置**仅供本机或隔离内网演示**。
- 正式对外前必须：修改管理员密码、禁用种子管理员、配置 TLS（HTTPS）、收敛 CORS 与访问来源、轮换 frp token。
- frp token、root 凭据属敏感信息，不要写入代码仓库；本文已省略，以实际配置为准。

---

## 附录：本次部署变更记录（2026-11-20）

1. 本地 nginx 补上缺失的 `location /api/v1/speech/tts` WebSocket 反代（原配置会导致朗读无声），备份在 `nginx.conf.bak.20261120-120430`。
2. 新建 `C:/nginx/temp/` 下 5 个临时目录，修复 `nginx -t` 的 `CreateDirectory` 报错。
3. 以 `-g 'daemon off;'` 前台模式启动 nginx，避免后台子进程被回收。
4. 启动 frpc，隧道 `ai-library-web`（本地 8080 → 远端 18080）注册成功。
5. 端到端验证通过：公网首页、静态资源、`/api/v1/health` 均 HTTP 200；服务端 frps 日志可见新连接。
6. 服务端 frps / nginx 配置**未改动**（既有 systemd 服务已满足需求）。

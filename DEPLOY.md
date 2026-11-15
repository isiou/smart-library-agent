# AI 图书馆智能系统部署指南

本项目采用**单机原生部署**：后端是一个 FastAPI + LangGraph ReAct Agent 进程，前端是 Vue 3 的静态构建产物。所有数据落在本地磁盘（SQLite + ChromaDB + 上传目录），**不需要外部数据库服务，也不需要 Docker**。

对话模型默认调用 **DeepSeek 在线 API**；向量化（`bge-m3`）与重排（`BAAI/bge-reranker-v2-m3`）固定使用本地模型以控制成本。

> **演示安全边界**：默认管理员 `admin / 123456`、无 TLS，仅适用于本机或隔离内网演示。绑定非 loopback 地址必须显式设置 `ALLOW_INSECURE_DEPLOYMENT=true`，否则启动失败。公网部署前必须改密、禁用种子管理员并配置 TLS。API 文档默认关闭；需要时设 `ENABLE_API_DOCS=true`。

## 安全基线

- **管理员口令**：演示种子固定为 `admin / 123456`，不做首登强制改密；这是刻意的演示取舍，不是生产默认。
- **令牌版本**：`users.token_version` 在管理员重置密码时自增，旧 JWT 立即失效；普通登出只清前端。
- **审计日志**：登录成功/失败、管理员重置密码、用户增删改写入 `app.audit` 结构化日志；不记录正文、密码、令牌或完整查询串。
- **请求关联**：响应头 `X-Request-ID` 与审计日志 `request_id` 对应；access log 不记录 query string。
- **健康检查**：`/health` 与 `/health/live` 是轻量存活检查；`/health/ready` 以 DB、Chroma 为核心依赖（失败 503），嵌入/DeepSeek/OPAC 失败作为 `degraded` 返回。
- **API 文档**：`ENABLE_API_DOCS=false` 时 `/docs`、`/redoc`、`/openapi.json` 均不注册。
- **JWT 有效期**：`ACCESS_TOKEN_EXPIRE_MINUTES` 默认 7 天，仅限内网演示；公网部署必须降到 24h 以内。
- **ChromaDB 不开网络端口**：本系统以嵌入式 PersistentClient 使用 ChromaDB（进程内读写，无服务进程）。**禁止 `chroma run` / server 模式，禁止对外暴露任何 Chroma 端口**（CVE-2026-45829「ChromaToast」，披露时无官方补丁）。
- **依赖漏洞例行检查**：用 venv 里的 `pip-audit`（可 `-r requirements.txt`）建议每月或每次升级 langchain 系依赖后执行一次。

## 历史密钥轮换

2026-10-27 已轮换并吊销历史提交中出现过的 Bocha 与 DeepSeek API Key。仓库不保存密钥值；部署方应在对应控制台确认旧 Key 已失效，并按 `backend/.env.example` 重新配置。若怀疑再次泄露，立即在供应商控制台吊销，而不是只替换本地 `.env`。

## 在线数据模式：off 与 on

`ONLINE_DATA_MODE` 是在线数据能力的总开关，默认 `off`。旧版的 `APP_ENV=local/online` 已重命名为 `ONLINE_DATA_MODE=off/on`，升级时请改配置（未设置时按 `off` 处理）：

| 能力                               | `off`           | `on`                                                 |
| ---------------------------------- | --------------- | ---------------------------------------------------- |
| 图书数据源                         | 强制本地 SQLite | 默认实时 OPAC，可用 `BOOK_DATA_SOURCE=db` 改回本地   |
| OPAC 热门榜 / 官网书单同步         | 关闭            | 由 `CATALOG_HIGHLIGHTS_SYNC_ENABLED` 控制            |
| 官网最新消息同步                   | 关闭            | 由 `LATEST_NEWS_SYNC_ENABLED` 控制                   |
| 官网服务指南 / 规章 / 阅读活动同步 | 关闭            | 由 `OFFICIAL_CONTENT_SYNC_ENABLED` 控制              |
| 公众号 API 同步                    | 强制 `none`     | 由 `WECHAT_SYNC_PROVIDER` 控制                       |
| 联网搜索 / 网页抓取                | 强制关闭        | 由 `SEARCH_PROVIDER` / `DEEPSEEK_FETCH_ENABLED` 控制 |

`ONLINE_DATA_MODE` **不控制对话模型**：`LLM_PROVIDER=deepseek` 在 off 下同样会调用外部 API。需要完全离线时另设 `LLM_PROVIDER=ollama` 与 `REFINE_PROVIDER=ollama`。

> 切换 `ONLINE_DATA_MODE` 不会自动清理同一数据库里已经导入的官网内容。off 下官网接口返回未启用、后台任务不运行，但已有行仍在库中；需要干净演示库时重建 `library.db`。

## 系统架构

```mermaid
graph TD
    subgraph LAN [校园内网 LAN]
        U1[用户浏览器<br>学生 / 教师]
        U2[用户浏览器<br>管理员]

        FE[前端静态站点<br>Vue 3 构建产物<br>Nginx 或 vite preview]

        BE[后端 FastAPI :8000<br>LangGraph ReAct Agent<br>31 个工具 · 158 个 API]

        DB[(SQLite<br>data/db/library.db)]
        CK[(会话检查点<br>data/checkpoints/checkpoints.db)]
        VDB[(ChromaDB<br>data/chroma_db)]
        UP[/上传文件<br>uploads/]

        OL[Ollama :11434<br>嵌入模型 bge-m3]
        RR[本地重排模型<br>BAAI/bge-reranker-v2-m3]
        DS[DeepSeek API<br>api.deepseek.com]

        U1 --> FE
        U2 --> FE
        FE -- /api 反向代理 --> BE
        BE --> DB
        BE --> CK
        BE --> VDB
        BE --> UP
        BE -- 嵌入 --> OL
        BE -- 重排 --> RR
        BE -. 对话 / 文档精炼 .-> DS
    end
```

## 前置条件

| 组件     | 版本 / 说明                                                      |
| -------- | ---------------------------------------------------------------- |
| Python   | **3.12+**（开发环境实测 3.14）                                   |
| Node.js  | **20.19+**（Vite 8 要求；实测 24.x）                             |
| npm      | **12.x**（`package.json` 已用 `packageManager` 固定，勿用 pnpm） |
| Ollama   | 必需。提供嵌入模型 `bge-m3`；若用本地对话模型则还需 `qwen3.5:4b` |
| DeepSeek | 默认对话/文档精炼/联网搜索与抓取 provider，需要一个 API Key      |
| 磁盘     | 约 3 GB（Ollama 模型约 1.1 GB + 重排模型约 2.2 GB + 数据）       |

> 联网搜索默认走博查 API（`SEARCH_PROVIDER=bocha`），可选百度千帆、自建 SearXNG 或
> DeepSeek 官方 Search（`SEARCH_PROVIDER=deepseek`），并用 `fetch_web_page` 抓取网页正文，
> **均不需要容器**。

## 1. 配置 DeepSeek API Key

```bash
cd backend
cp .env.example .env
```

编辑 `backend/.env`，至少填写：

```dotenv
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx
```

1. Key 申请地址：<https://platform.deepseek.com/>
2. 保持 `LLM_PROVIDER=deepseek`（默认值），模型名默认 `deepseek-flash`
3. 若需刷新模型名，对照 <https://api-docs.deepseek.com/quick_start/pricing>

> **缺少 Key 时的行为**：应用**不会**静默回退到本地模型，而是在第一次对话请求时**快速失败**并给出可操作的错误信息（提示设置 `DEEPSEEK_API_KEY`，或改用 `LLM_PROVIDER=ollama`）。这是有意设计——否则你会以为在用 DeepSeek，实际跑的是本地小模型。

**完全离线开发**（不接 DeepSeek）：

```dotenv
LLM_PROVIDER=ollama
REFINE_PROVIDER=ollama
```

**启用全部在线数据能力**（生产环境通常使用）：

```dotenv
ONLINE_DATA_MODE=on
BOOK_DATA_SOURCE=online
SEARCH_PROVIDER=bocha
BOCHA_API_KEY=sk-xxxxxxxxxxxxxxxx
DEEPSEEK_FETCH_ENABLED=1
CATALOG_HIGHLIGHTS_SYNC_ENABLED=1
LATEST_NEWS_SYNC_ENABLED=1
OFFICIAL_CONTENT_SYNC_ENABLED=1
```

`ONLINE_DATA_MODE=off` 时以上在线能力会被强制关闭；`BOOK_DATA_SOURCE`、`SEARCH_PROVIDER`、公众号 Provider 与各类同步开关都不再生效（只保持本地/演示数据）。

三类同步任务在应用启动后立即执行一次，之后按各自配置间隔运行；官网内容默认 24 小时。也可以在部署后手动执行：

```bash
cd backend
.venv/Scripts/python.exe scripts/sync_official_content.py --months 24
```

同步会把服务指南写入知识库、读者规章写入规章制度、阅读活动文章写入 `reading_articles`；全部以官网 URL 幂等更新，不覆盖管理员手工编辑的条目。

### 同步管理面板（`/admin/sync`）

管理员登录后（左侧导航「同步管理」位于「管理仪表盘」上方）打开 `http://127.0.0.1:5173/admin/sync`：

- 查看最新消息、热门榜/书单、官网内容与公众号四类同步的状态、上次运行、下次预计、耗时与产出；
- 修改每个任务的启用开关、间隔与阅读回溯月数；配置写入 `sync_settings`，优先于环境变量；
- 手动触发同步，任务在后台执行，页面自动轮询运行记录；
- 图表展示近 14 天运行趋势、最近状态分布与同步内容规模。

面板配置会在下一轮循环或进程重启后生效。要回退到环境变量默认值，删除 `sync_settings` 中对应行即可：

```bash
sqlite3 backend/data/db/library.db "DELETE FROM sync_settings WHERE task='official_content';"
```

## 2. 安装依赖

```bash
cd backend
python -m venv .venv

# Linux / macOS
.venv/bin/pip install -r requirements.txt -c constraints.txt

# Windows
.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints.txt

# 需要跑测试与 lint 时
.venv/bin/pip install -r requirements-dev.txt -r requirements.txt -c constraints.txt
```

> 虚拟环境位于 **`backend/.venv`**，不是项目根目录。
> `constraints.txt` 锁定当前已验证的运行时版本（尤其是 chromadb 1.5.9 与 langgraph/langchain 组合）。升级依赖时先改 constraints 并跑全量测试；不要只放宽 requirements 的下限。

## 3. 安装 Ollama 并拉取模型

```bash
# 安装 Ollama：https://ollama.com/download
ollama list

# 嵌入模型是必需的（与对话用哪个 provider 无关）
ollama pull bge-m3

# 仅当 LLM_PROVIDER=ollama 时才需要本地对话模型
ollama pull qwen3.5:4b
```

> **Ollama 服务端边界**：Ollama 服务端不在 `requirements.txt` 管理范围内，需保持更新（2025-26 年有多起高危通告）。`OLLAMA_HOST` 只绑 `127.0.0.1` 或内网可信地址，不要把 11434 暴露到公网；模型只从 Ollama 官方库拉取。

重排模型从 HuggingFace 下载，可用脚本一次完成：

```bash
cd backend
.venv/Scripts/python.exe pull_models.py                  # 嵌入 + 重排
.venv/Scripts/python.exe pull_models.py --reranker-only  # 只下重排
.venv/Scripts/python.exe pull_models.py --all-models     # 连本地对话模型一起
```

`pull_models.py` 会依据 `LLM_PROVIDER` 自动跳过不需要的本地对话模型；若系统未安装 `ollama` 命令，脚本会打印提示并继续处理后续模型，不再中断。

> **重排模型（约 2.2 GB）不下载也能用。** 后端启动时会**在后台线程**下载/加载它；在此期间 RAG 检索退化为按向量相似度排序，**不会阻塞请求**。日志中会出现 `Failed to load reranker model ... RAG will use simple score ordering`，下载完成后自动生效。

> **若日志里的缓存路径是 `C:\Users\<你>\.cache\huggingface` 而不是 `backend/data/hf_cache`，说明 `HF_HOME` 没生效** —— 见下方表格与「故障排查」。这不是权限问题，而是环境变量的设置时机问题。

### GPU 重排（可选）

默认从 PyPI 解析到的是 **CPU 版 PyTorch**；即使机器有 NVIDIA 显卡，重排仍会跑在 CPU。
要启用 GPU 重排，先按本机 Python、驱动选择 PyTorch 官方的 CUDA wheel，再设置
`RERANKER_DEVICE=auto`（或显式 `cuda`）。以下命令只是本机示例，版本必须与你的环境匹配：

```bash
cd backend
.venv/Scripts/python.exe -m pip install -r requirements.txt -c constraints.txt
.venv/Scripts/python.exe -m pip install \
  --index-url https://download.pytorch.org/whl/cu126 \
  --no-deps "torch==2.12.0+cu126"
.venv/Scripts/python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

- **不要**把 CUDA 版本写进 `requirements.txt`：CPU-only 部署仍应使用默认 wheel。
- 先跑完 `requirements.txt`，再用 `--no-deps` 替换 torch，避免顺带升级其它依赖。
- 若同时用 Ollama 跑本地对话模型，8GB 显存需要给对话模型和重排模型分配；显存不足时
  加载会回退 CPU，日志会记录实际设备。
- `auto` 在 CUDA 可用时用 GPU；显式 `cuda` 但 CUDA 不可用时记录警告并回退 CPU。

### HuggingFace 下载设置

| 变量          | 默认值                  | 说明                                                                                                                                                                                                                                            |
| ------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HF_HOME`     | `backend/data/hf_cache` | 模型缓存目录。**不要用全局 `~/.cache/huggingface`**，部分 Windows 下该目录不可写（报 `WinError 5`）。**该变量由 `app/config.py` 设置，不要改到 `reranker_service.py` 里** —— `huggingface_hub` 在自身 import 时就把路径固化了，晚设置等于没设置 |
| `HF_ENDPOINT` | `https://hf-mirror.com` | **默认国内镜像**；`off` 切回官方                                                                                                                                                                                                                |

## 4. 初始化数据

```bash
cd backend
.venv/Scripts/python.exe seed_data.py
```

示例数据：3 个用户、8 个位置、22 本图书、8 条规章、11 条知识条目、7 条借阅记录、11 个偏好标签、2 条推荐记录。脚本会同时把知识条目与规章写入 ChromaDB。

> **重要陷阱**：`seed_data.py` 在检测到库中已有图书时会**直接跳过**（打印 `Database already has N books, skipping seed.`），**不会**补做向量化。此时向量库是空的，RAG 检索会返回空结果。请改用管理端重建接口：
>
> ```bash
> TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login \
>   -d 'username=admin&password=123456' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
> curl -s -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/regulations/reindex-all
> curl -s -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/knowledge/reindex-all
> ```
>
> 或者（若界面上还没录入过自己的数据）删库重来最省事：
>
> ```bash
> rm -f data/db/library.db && rm -rf data/chroma_db
> .venv/Scripts/python.exe seed_data.py
> ```

### 导入图书馆开放数据（可选）

大赛附件提供 9 份数据集（约 410 万行）。导入后系统才有真实馆藏与真实的分类需求洞察：

```bash
cd backend
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset scholars --dry-run  # 先看规模，不写库
.venv/Scripts/python.exe scripts/import_lib_data.py --dataset all
```

| 数据集       | 产出                                             | 实测规模                          |
| ------------ | ------------------------------------------------ | --------------------------------- |
| `scholars`   | 特藏「红树学人档案」+ 知识图谱三元组             | 10,417 条 + 约 40 万条关系        |
| `books`      | 真实馆藏目录（书名/作者/ISBN/**索书号**/记录号） | 453,255 册                        |
| `borrowings` | 分类级借阅需求洞察                               | 需求侧洞察（分类缺口 + 热门题名） |
| `space`      | 座位 / 研讨室 / 门禁使用洞察                     | 290,221 行 + 7 条洞察             |

导入后 `library.db` 约 **612.8 MiB（约 613 MB）**，单次 `books` 导入约 **160 秒**。

**红树学人档案清理（建议在导入后执行一次）**：学者库是全学科作者，直接导入会在
「红树学人档案」里混入大量无关论文。清理脚本默认 dry-run，先看统计再写库：

```bash
cd backend
.venv/Scripts/python.exe scripts/clean_scholar_archive.py --sample 10
.venv/Scripts/python.exe scripts/clean_scholar_archive.py --apply
```

写库前会自动生成 `data/backups/scholar-cleanup-*.db`，报告写在同一目录；
`--rollback <备份.db>` 可恢复。规则在 `resources/scholar_cleanup_rules.json`，
默认只保留红树林主题论文、最少 2 篇，其余学人条目归档（不删除、不公开）。
裁剪过的条目需要重新建立向量索引。

> **导入需要 `openpyxl`**（读 `.xlsx`），已在 `requirements.txt` 中。
> 原始数据放在项目根的 `lib-data/`（约 107 MB，已 gitignore）。

三点必须知道的数据事实：

1. **读者标识是匿名化占位值**：读者数据 56,817 行只有 5,183 个唯一 ID，78.1% 对应多个院系。
   因此个性化、兴趣图谱、生命周期**无法用这份数据验证**，只能靠真实登录用户。
2. **借阅数据与馆藏目录的索书号交集仅 0.8%**（不同时期快照）。所以采购缺口只能做
   **分类级**结论（如「U 交通运输需求 2.64×」），**不能**说某本书需求高。
3. **导入是幂等的**，重复运行是更新而非重复插入；`--dry-run` 可先确认规模。

## 5. 启动后端

```bash
cd backend
.venv/Scripts/python.exe run.py      # Windows
.venv/bin/python run.py              # Linux / macOS
```

默认不注册 `/docs`；在 `.env` 设 `ENABLE_API_DOCS=true` 并重启后访问 <http://127.0.0.1:8000/docs>（Swagger，158 个端点，22 个 router）。

启动日志中会打印当前对话 provider，便于确认配置生效：

```
Chat provider: DeepSeek (deepseek-flash, thinking=disabled)
```

## 6. 构建并启动前端

```bash
cd frontend
npm ci --allow-remote=all   # 按 package-lock.json 安装（npm 12 需允许异源 resolved；勿用 pnpm）
npm run build   # 产物在 dist/
npm run dev     # 开发模式：http://localhost:5173
```

## 7. 验证

```bash
# 健康检查
curl http://127.0.0.1:8000/api/v1/health

# 登录
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -d 'username=admin&password=123456'
```

> `admin / 123456` 只用于本机演示；部署到任何可被外部访问的环境前必须修改密码，
> 并移除示例学生账号。

浏览器打开前端，用 `admin / 123456` 登录，然后：

1. 问一个政策类问题，例如「图书超期怎么罚款」——应正常流式输出；
2. 回答下方应出现 **「参考 N 条来源」**，展开可见条目名、分类、来源与相关度；
3. 刷新页面后引用仍在（已落库到 `chat_messages.sources`）。

检查向量库是否已填充：

```bash
cd backend
.venv/Scripts/python.exe -c "from app.database.chroma import get_chroma_client as g;c=g();print([(x.name,c.get_collection(x.name).count()) for x in c.list_collections()])"
```

期望 `knowledge_entries` 与 `regulations` 均大于 0。

## 性能调优：RAG 检索延迟

跨编码器重排是 CPU 检索链路上最慢的一环。实测（CPU，i7-12700H，14 线程）：

| 环节                        | 耗时       |
| --------------------------- | ---------- |
| 查询嵌入                    | ~0.2 s     |
| ChromaDB 查询（10+10 候选） | ~0.05 s    |
| **重排 20 个候选**          | **~3.6 s** |
| 重排 8 个候选               | ~1.4 s     |
| 重排 4 个候选               | ~0.7 s     |

也就是说，CPU 默认配置下每次检索约 **1.4 秒**花在重排上（约 180 ms/候选）。以下两个变量用于权衡：

| 变量                        | 默认 | 说明                                                                                             |
| --------------------------- | ---- | ------------------------------------------------------------------------------------------------ |
| `RAG_RERANK_MAX_CANDIDATES` | `8`  | 送入重排器的候选上限（各 collection 先轮流交错取，再截断）。8 → 约 1.4 s，4 → 约 0.7 s           |
| `RAG_RERANK_ENABLED`        | `1`  | 设为 `0` **完全关闭重排**：检索约 0.1 s 量级（本机参考值，视查询与设备而定），仅按向量相似度排序 |

调低上限只影响排序精度，实测把 20 降到 8 后，Top-5 结果完全一致。本机 CPU
（Python 3.14，14 线程）实测 8 候选约 0.886 秒；上表是更保守的参考值，不同 CPU 差异较大。

### GPU 重排实测

在 RTX 3070 Ti Laptop（8GB）上安装 `torch 2.12.0+cu126` 并设置
`RERANKER_DEVICE=auto` 后：

| 环节           | 耗时    |
| -------------- | ------- |
| 重排 8 个候选  | ~0.10 s |
| 重排 20 个候选 | ~0.10 s |
| 模型加载       | ~16.6 s |
| 加载后显存占用 | ~2.1 GB |

8 个候选相比本机 CPU 的 0.886 秒约快 **9 倍**；8 到 20 个候选的耗时差异很小，
说明 GPU 上瓶颈已转移到嵌入、ChromaDB 查询和模型生成。安装方式见上文
「GPU 重排（可选）」。若模型未就绪或 CUDA 加载失败，日志会记录实际设备并回退 CPU。

## 馆藏检索与 FTS 索引

启动迁移会创建 `books_fts` 与同步触发器；首次启动在后台回填 45 万册馆藏，实测约
12 秒、数据库增加约 137 MB（476 → 613 MB）。回填期间与 FTS 不可用时，搜索自动
回退到 `NOT INDEXED` 两段查询，不会报错。

| 查询                    | 路径                       | 实测中位数 |
| ----------------------- | -------------------------- | ---------- |
| `计算机`（≥3 字）       | FTS5 trigram               | 约 11 ms   |
| `三体` / `文学`（2 字） | `NOT INDEXED` 单次窗口查询 | 约 180 ms  |

- 回滚：设 `BOOK_SEARCH_FTS_ENABLED=false` 立即回到扫描路径；彻底回滚可删除
  `books_fts` 虚表、三个触发器和 `search_index_state` 行。
- 2 字中文查询不能依赖 trigram（少于 3 字符不生效），不要删除扫描兜底。
- 新增书目或修改 `title/author/isbn/call_no/marc_no` 时触发器会同步索引；批量
  直接写库后若发现 FTS 与库不一致，重启应用即可触发一次 `rebuild`。

## 长任务与任务状态

图谱重建、特藏关系重抽、AI 策展、特藏语义索引重建、活动链接导入、活动批量整理、
社群重算与热门快照刷新都返回 **202 Accepted**：

```json
{
  "task_id": "...",
  "status": "pending",
  "location": "/api/v1/admin/tasks/<id>"
}
```

- 管理员用 `GET /api/v1/admin/tasks/{task_id}` 轮询；`GET /api/v1/admin/tasks?active=1`
  查看运行中任务。状态为 `pending / running / done / failed / interrupted`。
- 同一任务 key 运行中重复触发返回 **409**，响应体带当前 `task_id`；不同 key 可并行。
- 任务状态快照在 `data/runtime/background_tasks.json`，保留最近 100 条；进程重启会把
  `pending/running` 标为 `interrupted`，不会自动重放。
- 任务内的业务写入使用独立数据库会话；结果在任务 `result` 中，错误在 `error` 中。

## 环境变量参考

完整清单见 [`backend/.env.example`](backend/.env.example)。`sync_settings` 中的面板配置优先于这里的默认值。

| 变量                                     | 默认值                                                | 说明                                                                                                               |
| ---------------------------------------- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `HOST` / `PORT`                          | `127.0.0.1` / `8000`                                  | 监听地址与端口                                                                                                     |
| `ALLOW_INSECURE_DEPLOYMENT`              | `false`                                               | 非 loopback 绑定必须显式设为 `true`；默认拒绝，避免把演示口令/无 TLS 暴露到公网                                    |
| `ENABLE_API_DOCS`                        | `false`                                               | 是否开放 `/docs`、`/redoc` 与 `/openapi.json`；生产保持关闭                                                        |
| `MAX_HISTORY_CHARS`                      | `24000`                                               | 对话历史字符预算；只统计历史，不含当前问题、附件与 RAG 上下文                                                      |
| `BOOK_SEARCH_FTS_ENABLED`                | `true`                                                | 馆藏 FTS5 检索；关闭或索引未就绪时自动回退两段扫描                                                                 |
| `ONLINE_DATA_MODE`                       | `off`                                                 | `off` 仅本地/演示数据；`on` 启用 OPAC、官网同步与联网搜索等全部在线数据能力                                        |
| `RELOAD`                                 | `False`（关闭）                                       | 改成 `True` 开启热重载（仅开发用；`.env.example` 默认关闭）                                                        |
| `TRUSTED_PROXY_IPS`                      | 空                                                    | 可信反向代理 IP/CIDR 白名单；仅配置后才读取其 `X-Forwarded-For`，如 `127.0.0.1,10.0.0.0/8`                         |
| `SECRET_KEY`                             | 空 → 自动生成                                         | 留空时生成并写入 `data/runtime/.secret_key`；**生产必须显式设置**                                                  |
| `DATABASE_URL`                           | 留空 → `<backend>/data/db/library.db`（**绝对路径**） | **仅支持 SQLite**；其他方言启动即报错。**不要手写成相对路径** —— 那样库文件会随 cwd 变化                           |
| `LLM_PROVIDER`                           | `deepseek`                                            | `deepseek` 或 `ollama`                                                                                             |
| `DEEPSEEK_API_KEY`                       | 空                                                    | 对话与文档精炼的 Key，**只在服务端读取，绝不从浏览器传入**                                                         |
| `DEEPSEEK_MODEL`                         | `deepseek-flash`                                      | 旧的 `deepseek-v4-flash` 为已退役别名                                                                              |
| `DEEPSEEK_THINKING`                      | `enabled`                                             | 是否开放「深度思考」开关；每轮默认仍不思考，用户手动开启                                                           |
| `DEEPSEEK_REASONING_EFFORT`              | `high`                                                | 深度思考强度：`low` / `high` / `max`；思考时不传 `temperature`，延迟与成本增加                                     |
| `DEEPSEEK_WEB_SEARCH_MODE`               | `api`                                                 | 联网实现：`api` 直连 Search/Fetch；`server` 由服务端执行（需 `ONLINE_DATA_MODE=on`，联网轮次强制思考）             |
| `DEEPSEEK_SAFETY_CHECK`                  | `off`                                                 | 内容安全审核：`off` / `low` / `high`；`high` 会强制思考（带客户端工具时的服务端约束）                              |
| `DEEPSEEK_MAX_OUTPUT_TOKENS`             | `0`                                                   | 单轮输出上限（token）；`0` 表示不显式限制                                                                          |
| `SPEECH_PROVIDER`                        | `auto`                                                | 语音引擎：`auto` 有 Key 走 DeepSeek、否则浏览器；`deepseek` 强制官方（无 Key 时语音不可用）；`browser` 强制浏览器  |
| `DEEPSEEK_TTS_VOICE`                     | `stella`                                              | TTS 音色：`stella`（女声）/ `tide`（男声）；越界值回落到 `stella`                                                  |
| `SPEECH_LIMIT`                           | `30`                                                  | 语音限流：10 分钟窗口内 ASR 与 TTS 合计次数（登录按账号、游客按 IP，与对话限流分桶）                               |
| `ATTACHMENT_PARSER`                      | `local`                                               | 附件解析：`local` 本地抽取 / `deepseek` Files API 服务端解析（需 Key，按页计费；要求 `LLM_PROVIDER=deepseek`）     |
| `DEEPSEEK_FILE_PURPOSE`                  | `text_recognition`                                    | Files API 解析方式：`text_recognition` 纯文字 / `rich_layout_recognition` 图文混排                                 |
| `KNOWLEDGE_OCR_PROVIDER`                 | `local`                                               | 知识库 PDF 导入识别：`local` pypdf / `deepseek` OCR（按页计费，失败回退 pypdf）                                    |
| `REFINE_PROVIDER`                        | `deepseek`                                            | 文档精炼 provider；`ollama` 超过 60000 字符会拒绝处理                                                              |
| `OLLAMA_BASE_URL`                        | `http://127.0.0.1:11434`                              | Ollama 地址（嵌入始终用它；刻意用 127.0.0.1 而非 localhost —— Windows 上 localhost 先解析 `::1`）                  |
| `EMBEDDING_MODEL`                        | `bge-m3`                                              | 本地嵌入模型                                                                                                       |
| `EMBEDDING_TIMEOUT_SECONDS`              | `120`                                                 | 单次嵌入调用超时上限。Ollama 挂住时没有上界会让检索整体排队；批量重建需要较宽的上限                                |
| `EMBEDDING_KEEP_ALIVE_SECONDS`           | `1800`                                                | Ollama 空闲多久后卸载嵌入模型；`-1` 永久保留，`0` 使用 Ollama 默认值。保留模型可避免首次检索重新加载约 2 秒        |
| `OLLAMA_CHAT_MODEL`                      | `qwen3.5:4b`                                          | 仅 `LLM_PROVIDER=ollama` 时的对话模型                                                                              |
| `RERANKER_MODEL`                         | `BAAI/bge-reranker-v2-m3`                             | 重排模型（始终本地）                                                                                               |
| `RERANKER_DEVICE`                        | `auto`                                                | `auto` / `cpu` / `cuda`；CUDA 不可用或加载失败时回退 CPU                                                           |
| `RAG_RERANK_ENABLED`                     | `1`                                                   | `0` 关闭重排                                                                                                       |
| `RAG_RERANK_MAX_CANDIDATES`              | `8`                                                   | 重排候选上限                                                                                                       |
| `RAG_TOP_K` / `RAG_RERANK_TOP_K`         | `10` / `5`                                            | 各 collection 召回数 / 最终保留数                                                                                  |
| `HF_HOME`                                | `backend/data/hf_cache`                               | 重排模型缓存目录（约 2 GB，**备份请排除**）                                                                        |
| `HF_ENDPOINT`                            | `https://hf-mirror.com`                               | **默认国内镜像**；`off` 切回官方                                                                                   |
| `RERANKER_WAIT_SECONDS`                  | `10.0`                                                | 重排未就绪时单次检索最多等待秒数（超时退化为相似度排序）                                                           |
| `RERANKER_RETRY_COOLDOWN_SECONDS`        | `300.0`                                               | 加载失败后的重试冷却，避免每次请求都重试下载                                                                       |
| `BOOK_DATA_SOURCE`                       | `db`                                                  | `db` 本地库 / `online` 真实 OPAC；`ONLINE_DATA_MODE=on` 时默认 `online`                                            |
| `OPAC_BASE_URL`                          | `http://catalog.xujc.com`                             | `BOOK_DATA_SOURCE=online` 时的 OPAC 地址                                                                           |
| `LATEST_NEWS_SYNC_ENABLED`               | `1`                                                   | 最新消息定时同步（仅 on 模式）                                                                                     |
| `LATEST_NEWS_SYNC_INTERVAL_HOURS`        | `1.0`                                                 | 最新消息同步间隔（小时）                                                                                           |
| `CATALOG_HIGHLIGHTS_SYNC_ENABLED`        | `1`                                                   | 后台同步 OPAC 热门榜与官网书单快照（仅 on 模式）                                                                   |
| `CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS` | `6.0`                                                 | 热门/推荐快照刷新间隔（小时）                                                                                      |
| `OFFICIAL_CONTENT_SYNC_ENABLED`          | `1`                                                   | 后台同步官网服务指南、读者规章与阅读活动档案（仅 on 模式）                                                         |
| `OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS`   | `24.0`                                                | 官网内容同步间隔（小时，最小 1）                                                                                   |
| `OFFICIAL_CONTENT_MONTHS`                | `24`                                                  | 阅读活动档案回溯月数（1–120）                                                                                      |
| `SEARCH_PROVIDER`                        | `bocha`                                               | `bocha` / `baidu` / `searxng` / `deepseek` / `none`；off 模式强制 `none`                                           |
| `BOCHA_API_KEY`                          | 空                                                    | 博查搜索 Key                                                                                                       |
| `BAIDU_API_KEY`                          | 空                                                    | 百度千帆 Key（免费额度 100 次/天）                                                                                 |
| `SEARXNG_BASE_URL`                       | `http://localhost:8080`                               | 仅 `SEARCH_PROVIDER=searxng` 时需要（需自建）                                                                      |
| `DEEPSEEK_SEARCH_API_KEY`                | 空 → 复用 `DEEPSEEK_API_KEY`                          | DeepSeek Search / Fetch 独立 Key（可选）                                                                           |
| `DEEPSEEK_SEARCH_BASE_URL`               | 空 → 复用 `DEEPSEEK_BASE_URL`                         | 搜索 API 基址（可选）                                                                                              |
| `DEEPSEEK_SEARCH_NEED_CONTENT`           | `0`                                                   | 1 = 搜索直接返回正文                                                                                               |
| `DEEPSEEK_SEARCH_CONTENT_MAX_CHARS`      | `1200`                                                | `need_content=1` 时每条结果的正文上限                                                                              |
| `DEEPSEEK_FETCH_ENABLED`                 | `1`                                                   | 0 = 关闭网页抓取工具；off 模式强制关闭                                                                             |
| `DEEPSEEK_FETCH_TIMEOUT_SECONDS`         | `20.0`                                                | Fetch 超时（秒）                                                                                                   |
| `DEEPSEEK_FETCH_MAX_CHARS`               | `6000`                                                | 抓取正文注入模型的上限                                                                                             |
| `WECHAT_SYNC_PROVIDER`                   | `none`                                                | `api` = 公众号 API 同步，需要 `WECHAT_APP_ID` / `WECHAT_APP_SECRET`；off 模式强制 `none`                           |
| `CORS_ORIGINS`                           | `http://localhost:5173,http://127.0.0.1:5173`         | 前端跨域来源；写 `*` 会自动关闭 allow_credentials                                                                  |
| `MAX_UPLOAD_SIZE_MB`                     | `50`                                                  | 知识库 PDF 上传大小上限（**须与前端 `PdfUploadDialog.vue` 的 `MAX_PDF_MB` 保持一致**，前端在选文件阶段就按它拦截） |
| `MAX_ATTACHMENT_BYTES`                   | `10485760`                                            | 对话附件单文件上限（字节）                                                                                         |
| `MAX_ATTACHMENTS_PER_MESSAGE`            | `4`                                                   | 单条消息最多附件数                                                                                                 |
| `MAX_ATTACHMENT_TOTAL_BYTES`             | `31457280`                                            | 单条消息附件合计上限（图片转 base64 后仍须低于请求体上限）                                                         |
| `ATTACHMENT_STORAGE_DIR`                 | 空 → `<backend>/data/attachments`                     | 对话附件原件目录；备份时须与数据库一起备份                                                                         |

## 联网搜索 provider 对比

| Provider   | 费用 / 额度                                                        | 大陆部署与适用范围                                                  |
| ---------- | ------------------------------------------------------------------ | ------------------------------------------------------------------- |
| `bocha`    | 按量计费；具体价格与试用额度以控制台为准                           | 国内搜索 API；适合网页搜索                                          |
| `baidu`    | 千帆百度搜索官方文档当前列出每月 1500 次免费额度，之后按量计费     | 大陆云服务；标准版支持网页、图片等模态；项目图片搜索使用此 Provider |
| `searxng`  | 自建免费，另计服务器与运维成本                                     | 适合有大陆可达自建实例的部署                                        |
| `deepseek` | 5 元 / 1000 次成功请求（Search / Fetch 分别计费，账号级 QPS 各 5） | 使用前确认部署机能访问对应 API 域名；不作为图片搜索 Provider        |

未配置凭据时，联网搜索与网页抓取工具会返回明确提示，**不会抛异常或静默失败**。

中国大陆部署建议优先使用百度千帆或博查的官方 API；图片搜索固定使用百度千帆图片模态，
复用 `BAIDU_API_KEY`，不依赖境外图片搜索站点。百度千帆标准版支持将 `image` 资源类型
加入 `resource_type_filter`；网页图片仍由后端安全缓存后通过同源地址提供。实际可用性
仍取决于部署机到服务域名的网络、账号权限和额度，首次上线前应在目标网络环境验证。

## Nginx 反向代理（可选）

示例配置见 [`frontend/nginx.example.conf`](frontend/nginx.example.conf)（代理到 `127.0.0.1:8000`）。

关键点：

- 静态站点指向 `frontend/dist`；
- `/api` 反代到后端 `127.0.0.1:8000`；
- **SSE 必须关闭缓冲**：`proxy_buffering off;`、`proxy_read_timeout 3600s;`（否则流式回答会一次性吐出）。
- **TTS 的 WebSocket 必须单独配一段 `location`**：`/api` 的 `proxy_set_header Connection ""`
  会删掉 `Upgrade`，浏览器握手拿不到 101，朗读直接失败且没有声音。单独声明的
  `/api/v1/speech/tts` 前缀更长，会优先命中，不影响其它接口：

  ```nginx
  location /api/v1/speech/tts {
      proxy_pass http://127.0.0.1:8000;
      proxy_http_version 1.1;
      proxy_set_header Upgrade $http_upgrade;
      proxy_set_header Connection "upgrade";
      proxy_set_header Host $host;
      proxy_set_header X-Real-IP $remote_addr;
      proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
      proxy_set_header X-Forwarded-Proto $scheme;
      # 后端在 60 秒无文本帧时主动收尾，代理超时给一点余量即可。
      proxy_read_timeout 120s;
      proxy_buffering off;
  }
  ```

  少写 `Upgrade` / `Connection` 时，nginx 会把握手当普通 HTTP 请求转发，后端回 400，
  现象是「点了朗读没有任何反应」，日志里看不到 TTS 相关错误。
  `frontend/nginx.example.conf` 已包含这一段。

- **必须显式设 `client_max_body_size`**：nginx 默认 1 MB，而后端的知识库 PDF 上限是
  `MAX_UPLOAD_SIZE_MB=50`、对话附件单文件默认 10 MB、单条消息合计默认 30 MB、
  语音识别单段录音 8 MiB。**8 MiB 是语音的下限**，配得更小于等于它时合法录音会在代理层
  被拒成 413（HTML 响应，前端解析不到 detail），表现为「转写失败」而没有具体原因。
  不写这一行时大文件在代理层就被拒成 413，请求根本到不了后端，报错看起来完全像后端的问题。
  **这四个上限是同一条上传链路的联动契约**：`MAX_UPLOAD_SIZE_MB`（须与前端
  `PdfUploadDialog` 的 `MAX_PDF_MB` 一致）→ `MAX_ATTACHMENT_BYTES` → nginx
  `client_max_body_size`（`nginx.example.conf` 写的 60m 按默认上限给出）→
  `client_body_timeout`（须 ≥ 客户端最慢上传预算；默认 60s 低于前端 100–260s 的
  上传超时预算，慢客户端会被中途 408）。**注意天花板与可调区间的关系**：后端
  `MAX_ATTACHMENT_BYTES` 可调至 64MB、`MAX_UPLOAD_SIZE_MB` 可调至 2048MB，均高于
  nginx 的 60m 天花板——按 DEPLOY.md 区间调大后端上限时，必须同步调高 nginx 的
  `client_max_body_size` 并 `nginx -s reload`，否则请求在代理层被静默拦下，其他层
  毫无感知；也不建议把 nginx 拉到 2048m（代理层失去第一道体积防线，属 DoS 权衡）。
  尤其注意 nginx 的 413 返回 HTML 而非 JSON，前端的 `extractErrorMessage` 解析不到
  detail，用户只会看到笼统的失败提示。
- **反代与后端同机时必须设 `TRUSTED_PROXY_IPS=127.0.0.1`**：后端只在受信代理的前提下才读
  `X-Forwarded-For`。留着不配，对话限流看到的「游客 IP」永远是代理地址本身，
  全体游客共用一个配额桶 —— 游客额度会变成全站额度。直连部署则相反，不要配它。
- **生产前端必须用同源相对路径**：`VITE_API_BASE_URL` 保持默认相对路径，`/api` 由 Nginx
  反代到后端。不要把内网地址写进该变量 —— 它会原样进入打包产物，等于对外公开内部拓扑。
- **前端超时三件套**：`VITE_API_TIMEOUT`（默认 30000，**必须 > 0**，写 0 会被忽略而不是"不限时"）、
  `VITE_API_RETRY_COUNT`（默认 3）、`VITE_API_RETRY_DELAY`（默认 1000）。上传类请求
  （知识库 PDF、对话附件）不走 `VITE_API_TIMEOUT`，而由 `api/client.js::uploadTimeoutForSize()`
  按文件体积计算（下限 60s，约 256 KB/s 追加）。
  调大 `VITE_API_TIMEOUT` 时必须同步下调 `VITE_API_RETRY_COUNT`：只有 GET/HEAD/OPTIONS 会自动重试，
  一次失败读请求的最坏等待约为 `timeout × (retryCount + 1)`。

## systemd 服务（Linux）

```ini
[Unit]
Description=AI Library Backend
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ailibrary
WorkingDirectory=/opt/ai-library/backend
EnvironmentFile=/opt/ai-library/backend/.env
ExecStart=/opt/ai-library/backend/.venv/bin/python run.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ai-library
sudo journalctl -u ai-library -f
```

> systemd 停止服务默认发 SIGTERM（`KillSignal` 默认值），`run.py` 已注册该信号并走与 Ctrl+C 相同的优雅收口，无需额外配置。

> 建议**单进程**运行。SQLite 是单写者，ChromaDB 是嵌入式持久化客户端，多 worker 会互相争用同一批文件。需要更高并发时应先把 SQLite 换成客户端/服务端数据库，而不是简单加 worker。

## 备份

| 内容                                      | 是否备份 | 说明                                                                  |
| ----------------------------------------- | -------- | --------------------------------------------------------------------- |
| `backend/data/db/library.db`              | ✅       | 全部业务数据。**导入开放数据后约 613 MB（612.8 MiB）**（45 万册馆藏） |
| `backend/data/chroma_db/`                 | ✅       | 向量索引（丢了可重建，但重建需重跑嵌入）                              |
| `backend/data/runtime/.secret_key`        | ✅       | 不备份会导致所有 JWT 失效                                             |
| `backend/uploads/`                        | ✅       | 上传的原始 PDF                                                        |
| `backend/data/attachments/`               | ✅       | 对话附件原件；与 `chat_attachments` 行一起恢复，缺文件会导致下载 404  |
| `backend/data/checkpoints/checkpoints.db` | ❌       | 会话短时状态，每轮对话结束即清理，可不备                              |
| `backend/data/hf_cache/`                  | ❌       | 约 2 GB 模型缓存，可重新下载                                          |

```bash
tar czf backup-$(date +%F).tar.gz \
  backend/data/db/library.db backend/data/chroma_db \
  backend/data/runtime/.secret_key backend/uploads backend/data/attachments
```

## 对话限流

`POST /api/v1/chat/messages` 对游客开放（有意的产品设计），但每条消息都会真实调用
DeepSeek 并计费。没有限流时，任何人都能匿名刷这个接口把额度烧光。

内置的内存滑动窗口限流（`app/utils/rate_limit.py`）：

| 身份     | 限流键    | 额度          |
| -------- | --------- | ------------- |
| 游客     | 客户端 IP | 10 分钟 20 条 |
| 登录用户 | 账号 id   | 10 分钟 60 条 |

超限返回 **429** 并带 `Retry-After` 头。

**游客按 IP 而不是 `session_id`**：后者由客户端自带、可以随手更换，拿它限流等于没限流。

> ⚠️ **这是进程内计数，前提是单进程部署。** 本项目本就单进程（SQLite 单写者 +
> 嵌入式 ChromaDB，多 worker 会互相争用）。若将来加 worker，必须先把计数换成
> Redis 之类的共享存储，否则额度会按 worker 数翻倍。

额度常量在 `app/utils/rate_limit.py` 顶部的 `GUEST_LIMIT` / `USER_LIMIT`，
按需调整即可，没有环境变量。

---

## 语音：引擎、计费与代理

语音有两条通道，由 `SPEECH_PROVIDER` 选择（默认 `auto`：有 `DEEPSEEK_API_KEY` 时用
DeepSeek，否则回退浏览器 Web Speech API；`deepseek` 强制官方引擎，缺 Key 时语音入口隐藏；
`browser` 强制浏览器）。语音**不受** `ONLINE_DATA_MODE` 闸门控制 —— 它是对话能力，
不是在线数据，所以 `LLM_PROVIDER=ollama` 配 DeepSeek 语音是合法组合。

| 能力            | 引擎       | 链路                                                         | 服务端限界                        |
| --------------- | ---------- | ------------------------------------------------------------ | --------------------------------- |
| 语音识别（ASR） | `deepseek` | 浏览器采集 WAV → `POST /api/v1/speech/asr` → `/v1/tools/asr` | 单段 ≤120 秒、≤8 MiB              |
| 语音合成（TTS） | `deepseek` | `WS /api/v1/speech/tts` → `/v1/tools/tts`，回 24 kHz PCM 流  | 单次 ≤1 万计费字符、≤64 KiB 文本  |
| 语音识别与合成  | `browser`  | 浏览器 Web Speech API，音频不出本机                          | 需要 HTTPS / localhost 安全上下文 |

引擎由 `GET /api/v1/speech/capabilities` 返回（`tts` / `asr` 两个键，取值
`deepseek` / `browser` / `none`），前端据此显示或隐藏麦克风与朗读按钮。

**计费**（DeepSeek 官方定价，官方限时 5 折；最终以控制台账单为准）：

- **TTS 3 元 / 万计费字符**，限时 5 折约 1.5 元 / 万；**汉字算 2 个计费字符**，
  其余字符算 1，所以 1 万计费字符约合 5000 个汉字。
- **ASR 0.78 元 / 小时**，限时 5 折约 0.39 元 / 小时，按音频时长计费。
- 因此单次朗读到 1 万计费字符上限约 3 元（折后约 1.5 元），单段录音到 120 秒上限
  约 0.03 元（折后约 0.015 元）—— 两个上限就是单次请求的成本天花板。

**限流**：`SPEECH_LIMIT`（默认 10 分钟 30 次）在 ASR 与 TTS 之间**共用一个桶**，
与对话限流（`GUEST_LIMIT` / `USER_LIMIT`）、AI 解读（`ANALYSIS_LIMIT`）、管理端
（`ADMIN_AI_LIMIT`）都分开。登录用户按账号、游客按 IP，游客 IP 仍走
`TRUSTED_PROXY_IPS` 的可信代理解析。TTS 在首帧受理时计一次，长连接不按音频时长重复计数。

**代理**：TTS 是 WebSocket，反向代理**必须转发 `Upgrade` 与 `Connection` 头**，
否则浏览器连不上、朗读按钮点下去没有任何声音（见下节 `location` 示例）。
ASR 走普通 POST，`client_max_body_size` **不得低于 8 MiB** —— 低于它时合法录音会在
代理层被拒成 413，返回 HTML，前端只能显示笼统的失败提示。

---

## 附件解析与知识库 OCR：双轨、计费与排障

两处文件解析各有独立开关，默认都走本地，**不显式开启就不产生新费用**：

| 场景            | 开关                     | `local`（默认）    | `deepseek`                                       |
| --------------- | ------------------------ | ------------------ | ------------------------------------------------ |
| 对话文档附件    | `ATTACHMENT_PARSER`      | 上传时本地抽取正文 | 首次发送时上传 Files API，用 `input_file` 块透传 |
| 知识库 PDF 导入 | `KNOWLEDGE_OCR_PROVIDER` | pypdf 提文本       | `/v1/tools/ocr` 按页识别，失败回退 pypdf         |

**组合约束**：`ATTACHMENT_PARSER=deepseek` 必须配 `LLM_PROVIDER=deepseek` —— 本地 Ollama
消费不了 `input_file` 内容块，配错时每一轮都会失败。不满足该组合时启动日志告警并强制降级为
`local`；缺 `DEEPSEEK_API_KEY` 只告警，运行期每次上传失败后回退本地文本。`KNOWLEDGE_OCR_PROVIDER=deepseek`
缺 Key 时 OCR 轨不启用、直接按 pypdf 运行，**日志里没有提示**（判定条件要求 Key 非空）。
`DEEPSEEK_FILE_PURPOSE` 取 `text_recognition`（默认，纯文字）或 `rich_layout_recognition`（图文混排）。

**计费**（以控制台账单为准）：

- **Files API 按解析页数计费，解析在首次发送时一次性完成**（成功页口径以控制台为准）；此后每一轮
  对话里的 `input_file` 内容按 token 计入上下文，所以同一份附件反复携带会重复计 token。
  `file_id` 复用（30 天有效期，距过期不足 1 小时或过期时间未知时重传）正是为了不重复付解析费。
- **知识库 OCR 1.5 元 / 千页**，按成功页数计费；`deepseek` 轨无论是否勾选整理都计一次
  `ADMIN_AI_LIMIT`（10 分钟 30 次），与 AI 解读、对话、语音三组桶独立。
- 游客附件与图片附件都不上传 Files API，不产生这两项费用。

**超时**：上传加服务端解析最长 120 秒，附件上传的客户端超时 180 秒、OCR 客户端超时 200 秒。
`deepseek` 轨的首次发送会在 SSE 首帧之前同步完成上传与解析，长文档的首字延迟可达数十秒；
`local` 轨（本地抽取在附件上传时已完成）没有这段等待。

**回退与清理**：任一环节失败都只记日志并按本地抽取文本回答，回合不会失败；日志关键字是
`附件 Files API 上传失败，回退本地文本` 与 `OCR 失败，回退 pypdf`。删除会话会 best-effort
删除远端文件（失败只记日志，不阻断删除），未被删除的文件由上游 30 天 TTL 清理。

---

## 故障排查

| 现象                                                                           | 原因                                                                               | 处理                                                                                                                                                    |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 首次对话报 `DEEPSEEK_API_KEY is not set`                                       | 未配置 Key                                                                         | 在 `backend/.env` 填 Key，或设 `LLM_PROVIDER=ollama`                                                                                                    |
| 对话报 400 / 图片上传失败                                                      | provider 拒绝图片或思考参数                                                        | 确认 `DEEPSEEK_MODEL=deepseek-flash` 且 `DEEPSEEK_THINKING=enabled`；文本模型不接受图片，附件端点会返回 422                                             |
| 向量化日志出现 `failed to vectorize ... (status code: 503)`                    | Ollama 未启动或模型未拉全                                                          | 启动 Ollama，`ollama pull bge-m3`，然后重跑 reindex                                                                                                     |
| RAG 检索返回空                                                                 | 向量库为空（seed 被跳过）                                                          | 见「初始化数据」的陷阱说明，用 reindex 接口重建                                                                                                         |
| 日志 `Failed to load reranker model`                                           | 重排模型未下载或下载中                                                             | 属正常降级；等待后台下载完成，或 `pull_models.py --reranker-only`                                                                                       |
| 每次 RAG 检索花 10 秒以上                                                      | 重排是 CPU 上最慢的一环                                                            | 调低 `RAG_RERANK_MAX_CANDIDATES`，或设 `RAG_RERANK_ENABLED=0`；有 NVIDIA GPU 时按「GPU 重排」安装 CUDA 版 torch                                         |
| 机器有 NVIDIA GPU，但日志显示 `on cpu`                                         | 默认安装的是 CPU 版 PyTorch，或 `RERANKER_DEVICE=cpu`                              | 按「GPU 重排（可选）」安装匹配的 CUDA wheel，设 `RERANKER_DEVICE=auto`，重启后确认日志为 `on cuda:0`                                                    |
| 重排报 `WinError 5 拒绝访问`，且日志路径含 `.cache\huggingface`                | `HF_HOME` 设置得太晚 —— `huggingface_hub` 在自身 import 时已固化缓存路径           | 确认 `HF_HOME` 在 `app/config.py` 中设置（而非 `reranker_service.py`）。`HF_HOME=backend/data/hf_cache` 且该目录已含约 2.2 GB 模型时，重启即恢复        |
| 重排下载报 `Distant resource does not seem to be on huggingface.co`            | 已默认走镜像，仍出现说明链路不稳                                                   | 确认 `HF_ENDPOINT` 未被设成 `off`；仍失败换其它镜像                                                                                                     |
| 前端 404 / 接口跨域                                                            | Nginx 或 CORS 配置                                                                 | 检查反向代理 `/api` 与 `CORS_ORIGINS`                                                                                                                   |
| 流式回答一次性全出                                                             | 代理缓冲未关闭                                                                     | 加 `proxy_buffering off;`                                                                                                                               |
| 转写返回 429 `请求过于频繁：…分钟内最多 30 次`                                 | `SPEECH_LIMIT` 在 10 分钟内被用满（ASR 与 TTS 共用）                               | 等窗口滑过，或调高 `SPEECH_LIMIT`；TTS 超限走 WebSocket 的 `error` 帧「语音请求过于频繁」，不返回 HTTP 状态码，所以只在转写上看到 429                   |
| 语音接口返回 503 `语音识别/合成服务未配置`                                     | `DEEPSEEK_API_KEY` 为空，或 `SPEECH_PROVIDER=deepseek` 但没配 Key                  | 补 Key，或把 `SPEECH_PROVIDER` 改回 `auto` / `browser`（无 Key 时 `deepseek` 会隐藏语音入口）                                                           |
| 语音接口返回 503 `暂时不可用`                                                  | 上游 429/5xx/超时，或网络不通                                                      | 服务端日志有 `ASR upstream returned HTTP n` / `TTS bridge failed`；按上游状态与账号额度处理，本地不自动重试                                             |
| 语音接口返回 422                                                               | 音频形状不合规（非 16 位 PCM WAV、超 120 秒、超 8 MiB、空录音）                    | `detail` 会写明原因；浏览器端只应上传 `utils/audioRecord.js` 编出的 WAV（`MediaRecorder` 的 webm/opus 不被接受）                                        |
| 点朗读没有任何声音，且无报错                                                   | 反向代理没转发 `Upgrade` / `Connection`，WebSocket 握手失败                        | 按「Nginx 反向代理」补 `/api/v1/speech/tts` 的 `location`，`proxy_http_version 1.1` + `Upgrade` 头                                                      |
| 朗读进行到一半中断                                                             | 单次超 1 万计费字符 / 64 KiB 文本，或 60 秒没有新文本帧                            | 前端预检会先拦「朗读文本过长」；空闲超时是后端的正常收尾，重试即可                                                                                      |
| 局域网 HTTP 下没有麦克风按钮                                                   | 非安全上下文（HTTP 非 localhost）                                                  | 用 HTTPS 或 localhost / 127.0.0.1 访问；这是浏览器的采集限制，不是后端开关                                                                              |
| 带附件的回答只概括、没有文档正文，日志 `附件 Files API 上传失败，回退本地文本` | Files 上传或解析失败（4xx 文件不被接受、5xx、超时，或缺 Key）                      | 该轮已按本地抽取文本回答；核对 Key 与网络。日志里出现「文件格式或大小不受支持」说明是 4xx，原样重传不会成功，换 PDF/DOCX 或改 `ATTACHMENT_PARSER=local` |
| 带附件的首条消息几十秒没有首字                                                 | `deepseek` 轨在 SSE 首帧之前同步上传并解析，上游解析预算 120 秒、客户端超时 180 秒 | 属预期行为，不是挂死；不想等这段延迟就把 `ATTACHMENT_PARSER` 设回 `local`                                                                               |
| 知识库 PDF 导入日志出现 `OCR 失败，回退 pypdf`                                 | OCR 上游失败、超时或响应畸形（4xx/5xx 都折算成同一句）                             | 导入仍会完成（用 pypdf 的结果）；反复出现时核对 Key 与配额，或把 `KNOWLEDGE_OCR_PROVIDER` 改回 `local`                                                  |
| 知识库 PDF 上传返回 429 `请求过于频繁`                                         | `deepseek` OCR 轨每次上传都占一次 `ADMIN_AI_LIMIT`（10 分钟 30 次）                | 等窗口滑过；`local` 轨只在勾选整理时占该桶                                                                                                              |
| 多个无关接口同时 500，日志 `database is locked`，连登录都失败                  | 某个写操作长时间持有事务（历史上是馆藏分析把整张 `books` 表读进内存）              | 连接已设 `journal_mode=WAL` 与 `busy_timeout=15000`，写者不再阻塞读者。若仍复现，检查是否有新的全表扫描/长事务，而不是调大超时                          |

## 开发与测试

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q                  # 1508 个测试，全部离线
.venv/Scripts/python.exe -m ruff check                 # 静态检查（app + tests）
.venv/Scripts/python.exe -m ruff format --check        # 格式检查

cd ../frontend
npm run format:check
```

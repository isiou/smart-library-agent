# 全量优化结果（2026-11-06）

- 依据：[`2026-11-06-full-review.md`](2026-11-06-full-review.md)
- 范围：先修 P0/P1 与低风险 P2/P3，再做事务边界、Chroma 写锁、可观测性等结构性优化；大重构与产品决策项留到下一轮。
- 性质：未提交 Git、未新增依赖、未修改生产数据库/向量库/上传目录；前端构建写 `frontend/dist`（gitignore），后端测试使用隔离库。

> 说明：后端实现子任务首次执行中断，未留下未完成代码；本轮由负责人接管并完成剩余修复与全量验证。

## 1. 已完成

### 1.1 P1（全部完成）

| ID | 修复 | 证据/测试 |
|---|---|---|
| B-02 | `run.py` 增加 `_run_server`：`serve` 与 `stop_event` 先到者决定退出；uvicorn 提前返回且未监听时非零退出，保留 Ctrl+C | `backend/tests/test_init_scripts.py::TestRunServerExit` |
| B-03 | 官网同步新建知识/规章先 `commit()` 拿 id，再在事务外嵌入；读事务在抓取前结束 | `backend/tests/test_official_content.py` 的 `in_transaction() is False` 断言 |
| B-04 | OpenAI 显式连接/读超时 + `max_retries=0`；ChatOllama `client_kwargs/async_client_kwargs` 超时；新增 `run_llm` 专用有界池、排队信号量、总预算；覆盖 analysis/promotion/activity/PDF/special/latest_news | `test_document_parsing.py::TestRunLLM`、`test_analysis.py`、`test_official_content.py`；全量 pytest |
| B-10 | 馆藏检索按空格拆词，词间 AND、每词跨 5 字段 OR；单关键词仍走 FTS；`q` 长度 200、最多 8 词；两条路径 `ORDER BY title, id` | `test_book_search_fts.py`：`三体 黑暗森林`、2 字多词、1000 词 422、同名分页 |

### 1.2 P2（本轮完成）

| ID | 修复 |
|---|---|
| B-05 | 知识/规章重建、索引管理、特藏重建、策展、阅读推广、官网同步：读事务先收口，嵌入/LLM 前确保无未提交事务，逐条/分批短事务回写 |
| B-06 | 启动时把遗留 `knowledge_entries.status='processing'` 标为 `failed` 并写可读原因；`test_knowledge.py` 覆盖 |
| B-07 | 展览详情对归档 item 不返回标题/责任者/提要/来源；删除被已发布展览引用的特藏返回 409；`test_special_archive.py` 覆盖 |
| B-08 | `/health/ready` 公开响应只给固定类别文案，异常详情写日志（request_id）；`test_security_baseline.py` 覆盖 |
| B-09 | 在线目录三个读端点注入 `get_optional_user`，登录按账号、游客按 IP |
| B-13 | 荐书分类同时匹配英文种子值与中图法前缀（`I 文学`、`TP` 等）；`test_book_recommend_category.py` 覆盖 |
| B-15 | `CHECKPOINT_DB_PATH`/`UPLOAD_DIR` 支持环境变量；conftest 指向 `data/.pytest/p<pid>`；`test_env_contract.py` 断言 |
| B-16 | `RAGService` 写路径加进程级可重入锁；嵌入在锁外，避免写锁跨网络 |
| B-18 | 日志过滤注入 request_id；uvicorn default/access 格式带 request_id；`test_security_baseline.py` 覆盖过滤器 |
| B-19 | 知识库 PDF 上传先读页数，超过 `MAX_PDF_PAGES=200` 返回 413；后台处理再传防御性上限 |

### 1.3 P3（本轮完成）

- 管理端图书创建/更新：`IntegrityError` → 409（唯一约束）/422（外键）。
- 还书 `still_out` 同时统计 `borrowed` 与 `overdue`。
- 任务表 `_trim` 跳过活动任务后继续淘汰终态任务。
- 删除 `registry.py` 重复注册的 `search_latest_news`。
- `AnalysisOut.provider` 写入实际解析后的 provider。
- 馆藏检索与空关键词浏览统一 `ORDER BY title, id`。
- 文档 D-01–D-15 全部修正；`check_docs.py` 通过。
- 前端 F-03：DH/布局 45 处硬编码颜色收敛为 23 个 `--dh-*` 令牌（两套主题同值，零视觉变化）。
- 前端 F-08/F-09/F-12/F-13 经核实已修复或不成立；F-06 确认 ECharts 已按需注册，不做无效改动。
- `start.py` 用 `/health/live` 做就绪探针；`ENABLE_API_DOCS` 默认关闭时不再打印不可访问的 `/docs` 链接。

### 1.4 验证结果

| 检查 | 结果 |
|---|---|
| 后端全量 pytest | **1185 passed / 3 skipped / 1188 collected**，96.75 s |
| 后端 ruff | `All checks passed!` |
| 后端 ruff format | `219 files already formatted` |
| `check_docs.py` | 10 项计数全部一致（tests=1188、test_files=69） |
| 前端 `npm run verify` | 12 个守卫全过；导航 15、图标 15、CSS 变量 164 |
| 前端 `npm run build` | 4864 modules，约 0.9 s；构建成功 |
| 前端 `npm run format:check` | 全部符合 Prettier |
| 构建体积 | GraphCanvas 1,423.79 KiB / 409.79 KiB gzip；echarts 663.77 / 224.03；LibraryLayoutView 610.97 / 155.49；首屏未变 |

## 2. 未完成 / 待确认

### 2.1 P0 发布动作（未执行）

12 个产品相关新文件仍未纳入 Git（`STYLE-DESIGN.md` 已按清理要求删除）：

`backend/app/routers/layout.py`、`backend/app/schemas/layout.py`、
`backend/app/services/layout_service.py`、`backend/resources/library_layout.json`、
`backend/tests/test_layout.py`、`frontend/scripts/verify_layout_geometry.mjs`、
`frontend/src/api/layout.js`、`frontend/src/components/common/ThemeToggle.vue`、
`frontend/src/components/layout-map/`、`frontend/src/composables/useThemeMode.js`、
`frontend/src/utils/chartTheme.js`、`frontend/src/views/LibraryLayoutView.vue`。

当前工作树门禁全绿是因为这些文件实际存在；**按“只提交已跟踪文件”发布仍会失败**。本轮未执行 `git add`/`commit`，发布前必须把它们与已跟踪修改一起纳入版本控制，并在干净 clone 上重跑门禁。

### 2.2 产品决策项（未改）

- B-11 活动 REST 需登录 vs 对话工具游客可读。
- B-14 知识库详情对游客开放。
- B-30 `/health/ready` 把嵌入当核心依赖。
- B-31 社区读者列表返回登录用户名 / 管理内容审计覆盖。

### 2.3 结构性项（下一轮）

- B-12 知识/规章重建、公众号同步、单条 refine 仍在请求线程内同步执行。
- B-17 重排仍在 RAG 池内；LLM/RAG 已分池，但重排与嵌入未彻底分池。
- B-20 向量化失败的状态码/字段契约未统一。
- B-26 布局统计永久缓存无失效；B-27 死代码；B-28 注释漂移；B-30 readiness 分层。
- F-01/F-02 `SpecialCollectionView`（2936 行）与 `AdminDashboard`（1856 行）拆分。
- F-11 流式 Markdown 增量渲染；F-04/F-05/F-06 进一步拆 chunk（当前均懒加载，非首屏）。
- `check_docs.py` 扩展路由记录/组件/侧栏/权限页面计数。

### 2.4 未实测

- 浏览器/SSE/移动端/暗色主题实际渲染。
- 真实 DeepSeek/Ollama/OPAC/微信/搜索 Provider。
- 并发压测与 `SQLITE_BUSY_SNAPSHOT` 复现；Chroma 并发写压测。
- `pip-audit`/`npm audit`；干净 clone 构建；3 个 skipped 用例原因。
- LLM 超时使用 mock 验证，未在真实慢网关上测 P95/线程占用。

## 3. 风险与回滚

- **P0 未关闭**：发布物完整性仍需人工 `git add`；这是当前最大交付风险。
- **事务边界修复**：单测与全量测试通过，但未做“重建期间持续写入”的并发压测；上线前建议在隔离库做一次并发验证。
- **Chroma 写锁**：只保证单进程内互斥；项目仍是单进程假设，不能据此加 worker。
- **LLM 预算**：默认连接 10s/读 180s/总 240s；分析 90s、活动/推广 120s、PDF 240s。慢模型/超大文档可能触发可读超时，需要按部署设备调 `LLM_*` 环境变量。
- **前端令牌化**：两套主题使用原值，未做浏览器视觉走查；若后续调整暗色 DH 配色，只需改 `style.css`。
- 回滚：所有修改未提交，可按文件回退；无 schema 迁移、无新依赖；`LLM_*` 新配置有默认值，旧 `.env` 不配置也能启动。

## 4. 追加变更：特藏数字人文暖色恢复

按用户要求，将特藏数字人文页面恢复为之前的暖色版本，同时保持全局 slate + 亮蓝主题不变：

- `style.css` 的 `--dh-paper` / `--dh-surface` / `--dh-surface-2` / `--dh-ink` / `--dh-ink-soft` / `--dh-line` / `--dh-field` / `--dh-radius` 恢复为暖纸值（亮色 `#f4efe4` / `#fbf8f0` / `#ece3d2` / `#241f19` / `#6b6153` / `#d8cbb4` / `#fffdf8` / `4px`）；暗色块补回 `#111214` / `#191a1c` / `#232427` / `#f0e9dc` / `#b9b0a1` / `#383630` / `#202124`。
- `SpecialCollectionView.vue` 的 `.special-view` 作用域内把旧版块仍在用的 `--color-*` 重新映射到 `--dh-*`，避免输入框、焦点标签等留下 slate 冷色孤岛；`.dh-modal` 同步映射，覆盖 Teleport 弹窗。
- `ExhibitionView` / `ScholarProfileView` 直接使用 `--dh-*`，随共享令牌恢复暖色。
- `AGENTS.md` 与 `frontend/README.md` 的视觉说明同步为“全局 slate + DH 独立暖纸子主题”。
- 验证：`npm run verify`、`npm run build`、`npm run format:check` 全部通过；CSS 变量仍为 164 个，首屏关键路径未变。
- 浏览器实测（本地 5173 `/special`）：已确认暖纸底、深色 hero 与赭红强调恢复；截图仅用于临时核对，未入库。

## 5. 项目清理

- 删除 `.workbuddy-ai/`（约 32 MB，审查/优化工作记录）、`STYLE-DESIGN.md`、`backend/chroma_probe_8xn0ucec/`、`backend/scripts/.tmp/`、`backend/hfprobe_vdczvfem/`（历史误跟踪的探针缓存）、`backend/pip-metadata-h4irki51/`、`backend/pytest-of-Administrator/`、`backend/torchinductor_Administrator/`、`backend/data/.pytest/`（约 88 MB）、`backend/data/*_dev.log`、`backend/log/`、`frontend/log/`、`frontend/dist/`、根/后端 `__pycache__`、`.ruff_cache`。
- `.gitignore` 新增 `.workbuddy-ai/`、`backend/chroma_probe_*/`、`backend/hfprobe_*/`、`backend/scripts/.tmp/`，避免再次产生。
- 保留 `docs/review/` 审查报告、`backend/data/library.db`/`chroma_db`/`hf_cache`/`backups`、`backend/uploads`、`backend/.venv`、`frontend/node_modules`、`lib-data`、`presentation`。
- `backend/.pytest_cache` 因目录权限被系统拒绝删除；`backend/log/backend.log` 被正在运行的本地后端进程占用，未能删除。两者都在 gitignore 内，不影响运行。
- `STYLE-DESIGN.md` 删除后，视觉规范统一指向 `style.css` 令牌层；`AGENTS.md` 与 `frontend/README.md` 已同步。

## 6. 结论

本轮完成了审查报告中的全部 P1、主要 P2 与低风险 P3，并通过后端全量测试、ruff/format、check_docs、前端 verify/build/format。当前工作树仍是**可演示、可回归**的状态；公开部署前还需关闭 P0 发布动作、处理产品决策项与结构性项，并完成真实浏览器/模型/并发验证。

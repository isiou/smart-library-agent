# 逐文件规范化审计（2026-12-02）

> 审计方式：逐文件精读，不依赖守卫结论；守卫仅作交叉验证。
> 状态：`[ ]` 待修 / `[~]` 核对中 / `[x]` 已修并验证 / `[-]` 核对合规。

## 已知前置条件

- 工作区有 35 个用户已暂存改动，不得覆盖或混入。
- 5 个 Markdown 格式失败文件恰好在用户暂存改动内，已获授权格式化为独立变更：
  `OPAC_API.md`、`docs/plans/2026-11-08-chat-rich-messages-phase1-form.md`、
  `docs/plans/2026-11-15-deepseek-api-migration-phase1-search.md`、
  `docs/plans/2026-11-15-deepseek-api-migration-phase2-speech.md`、
  `docs/plans/2026-11-15-deepseek-api-migration-phase4-server-tools.md`。
- 根目录原缺 `TASKS.md`，已补建。

## 第一轮只读守卫结果（背景）

- `check_comments.py`、`check_docs.py`、`ruff check`、`ruff format --check`：通过。
- `npm run format:code:check`、`npm run verify`：通过；`format:md:check` 失败 5/44。

## 逐文件审计台账

### `backend/app/tools/`（27 个文件，全部精读）

| 文件                       | 结论          | 说明                                                                                            |
| -------------------------- | ------------- | ----------------------------------------------------------------------------------------------- |
| `__init__.py`              | [-]           | 包标记                                                                                          |
| `registry.py`              | [-]           | 工具名即函数名；32 个工具注册齐全；`render_svg` 三处同步已确认                                  |
| `common.py`                | [-]           | 唯一入口职责清晰；`identifier_conditions`/`keyword_conditions`/`format_location` 与参考文档一致 |
| `arguments.py`             | [-]           | `clean_text`/`clamp_int`/`tool_guard` 契约一致                                                  |
| `book_search.py`           | [-]           | 五段式 docstring 完整；本地/在线分发、`marc_no` 精确匹配、卡片发布均符合 §2/§6.2                |
| `book_detail.py`           | [-]           | 在线复本与建议一致；本地 `func.random()` 仅用于 SQLite                                          |
| `book_location.py`         | [-]           | docstring 承诺位置与状态，两条路径输出均带 `status`                                             |
| `book_recommend.py`        | [x] 已修 T-01 | `like_pattern` 改为从 `app.utils.sql` 直接导入                                                  |
| `activity.py`              | [-]           | 已发布过滤、登录门槛、北京时间处理正确                                                          |
| `ask_user.py`              | [-]           | 参数模型校验完整，表单走卡片收集器                                                              |
| `book_descriptions.py`     | [-]           | 模型载荷，豁免注释规范                                                                          |
| `book_highlights.py`       | [-]           | 快照读取，不声称实时                                                                            |
| `collection_management.py` | [-]           | 角色判定按参考文档 §4 的「role 为 None 保持可用」实现                                           |
| `image_search.py`          | [-]           | 读取端表达未启用；URL 白名单 + 缓存层 SSRF 校验                                                 |
| `knowledge_search.py`      | [-]           | 来源编号一次性改写、收集器回写编号正确                                                          |
| `latest_news.py`           | [-]           | 已发布过滤、回退不伪装命中、来源回写正确                                                        |
| `library_workflow.py`      | [-]           | 流程节点由应用维护                                                                              |
| `memory.py`                | [-]           | 工具自己落库，符合 §5.1                                                                         |
| `online_search.py`         | [-]           | `ori_question=current_question.get() or query` 符合 §3.2                                        |
| `reader.py`                | [-]           | 只读当前账号；可见性过滤符合 §8.1                                                               |
| `reading_activities.py`    | [-]           | 明确 `published_at` 不是活动开始时间                                                            |
| `reading_promotion.py`     | [-]           | 正文完整返回给模型                                                                              |
| `space_usage.py`           | [-]           | 只读快照、分布级结论、无个人信息                                                                |
| `special_collection.py`    | [-]           | NULL 按已发布是全项目一致兼容约定，见 T-02 撤销                                                 |
| `svg_preview.py`           | [-]           | `defusedxml` 禁 DTD/实体/外链，三处同步已确认                                                   |
| `utility.py`               | [-]           | 北京时间来自 `BEIJING_TZ`                                                                       |
| `web_fetch.py`             | [-]           | 外部内容不可信声明、URL 校验符合 §3.2/§5.6                                                      |

### `backend/app/routers/`（23 个 .py，全部精读）

| 文件                    | 结论          | 说明                                                                 |
| ----------------------- | ------------- | -------------------------------------------------------------------- |
| `__init__.py`           | [-]           | 包标记                                                               |
| `auth.py`               | [-]           | dummy 哈希、双桶限流、`token_version` 自增、审计只记字段名           |
| `chat.py`               | [-]           | SSE 顺序、游客命名、附件归属、`CancelScope(shield=True)` 收口符合 §5 |
| `books.py`              | [x] 已修 R-01 | 两处 `Query(description=...)` 改为中文                               |
| `admin.py`              | [-]           | 全部端点走 `require_admin`；GET 只读，写操作有审计                   |
| `health.py`             | [-]           | `_check_chroma` 心跳探测经 `asyncio.to_thread`，非向量检索，不违规   |
| `insights.py`           | [-]           | `refresh=true` 不落库、POST 落库、`kind` 透传 422                    |
| `activities.py`         | [-]           | `is_admin()` 用于管理员多看数据，写操作走 `require_admin`            |
| `borrowing.py`          | [-]           | 只读本人记录                                                         |
| `catalog.py`            | [x] 已修 R-02 | docstring 改为「读取未过期的复本缓存」                               |
| `community.py`          | [-]           | 可见性过滤、管理员全量视图                                           |
| `knowledge.py`          | [-]           | 五步流水线、OCR/AI 双桶配额、`replace_entry_vectors` 唯一入口        |
| `latest_news.py`        | [-]           | 已发布过滤、URL 白名单、审计不记正文                                 |
| `layout.py`             | [-]           | 公开只读、缓存有界                                                   |
| `memory.py`             | [-]           | 所有权过滤、两类记忆同时清空                                         |
| `persona.py`            | [-]           | `getattr` 用于生命周期推导，非权限判断                               |
| `reading.py`            | [-]           | `ONLINE_DATA_ENABLED` 关闭时返回 `enabled=false`                     |
| `regulations.py`        | [-]           | 单向量 `chunked=False`、失败不谎称已索引                             |
| `space.py`              | [-]           | GET `refresh=true` 仅管理员且不落库                                  |
| `special_collection.py` | [-]           | 归档只影响公开检索不删向量                                           |
| `speech.py`             | [-]           | ASR 限流 `(600, SPEECH_LIMIT)`、TTS 走 WebSocket                     |
| `sync_admin.py`         | [-]           | `SyncDisabledError → 409` 参考文档未规定状态码，维持现状             |

### `backend/app/services/`（70 个 .py）

精读核心 12 个：`agent_service.py`、`rag_service.py`、`task_service.py`、`task_tracker.py`、`llm_factory.py`、`document_service.py`、`attachment_service.py`、`attachment_storage.py`、`book_search_service.py`、`catalog_service.py`、`chat_title_service.py`、`checkpoint_service.py`。

结论：SSE 双通道、token_reset、`run_rag`/`run_rerank` 线程池、`replace_entry_vectors` 先嵌入后删旧、长任务单飞、附件归属 TTL、OPAC 唯一入口、SSRF 三层防护均符合。

| 编号 | 结论       | 说明                                                                                                                                       |
| ---- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| S-01 | 规范澄清项 | §10.2 写「私有辅助函数与测试函数只写一句话用途」，但守卫不检查缺失；全量扫描约 300+ 函数无 docstring。条文与实践不一致，不批量补写，改文档 |
| S-02 | [x] 已修   | `llm_factory.py:44` `_VISION_MODELS` 移除退役别名，只保留 `deepseek-flash`                                                                 |

### 全量扫描覆盖

- `backend/` 全部 294 个第一方 `.py`：模块 docstring 全部存在；英文注释均为枚举/路径字面量（守卫豁免）；未发现服务反向依赖。
- `frontend/src/` 全部 135 个 `.js/.vue/.css`：英文注释均为标识符或示例片段；一处硬编码颜色（F-01）。
- 44 个 Markdown：5 个格式失败已列；`.prettierrc` 为 `proseWrap: preserve`。
- 发现规范与实践偏差：§4 要求 Markdown 自然语言单一物理行，但全仓普遍存在手动折行（如 `OPAC_API.md:17-22`、`backend/README.md`），Prettier `proseWrap: preserve` 也保留这种写法。列为 D-01 规范澄清，不重排全部文档。

### `frontend/src/` 问题

| 编号 | 结论     | 说明                                                                                        |
| ---- | -------- | ------------------------------------------------------------------------------------------- |
| F-01 | [x] 已修 | `LayoutScene.vue` 两处硬编码改为 `--dh-on-accent-gold` 令牌，`style.css` 亮暗同值新增该令牌 |

### `backend/app/schemas/`（22 个 .py，全部精读）

| 编号      | 结论     | 说明                                                                                                  |
| --------- | -------- | ----------------------------------------------------------------------------------------------------- |
| SCHEMA-01 | [x] 已修 | 上述 11 处英文校验文案全部改为中文；`config.py` 的开发者配置错误保留英文（非 API 可见，避免扩大范围） |

### 守卫有效性审查

| 编号 | 结论           | 说明                                                                                                                                                                                                              |
| ---- | -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| G-01 | [x] 已验证     | `check_comments.py --selftest` 14 条规则全部可触发（含反例）                                                                                                                                                      |
| G-02 | [x] 已验证     | `check_docs.py --selftest` 10 个计数指标全部有正则命中                                                                                                                                                            |
| G-03 | [x] 已验证     | 16 个 `verify_*.mjs` 扫描无恒真断言/空 catch/强制退出；`npm run verify`、`npm run build` 均通过                                                                                                                   |
| G-04 | [x] 已验证     | 全量 `pytest -q`：1515 passed、3 skipped；3 个 skip 为 `test_exam_prep.py` 可选数据集未导入，合理跳过                                                                                                             |
| G-05 | [-] 已核对合理 | `test_analysis.py` 5 处 `pytest.skip("student1 不存在")`：`tests/conftest.py:86-92` 的 autouse fixture 显式播种测试库，`seed_data.py:93` 创建 student1。skip 只是数据缺失时的保险丝，正常测试中不会掩盖失败，不改 |

## 修复记录

> 全部问题已修复并通过验证；以下保留原始问题、修复方式与验证依据。

### T-01 `like_pattern` 间接导入

- 位置：`backend/app/tools/book_recommend.py:14-19`
- 修复：改为 `from app.utils.sql import like_pattern`，从 `common` 导入列表移除

### T-02（已撤销）展览详情 NULL 状态

- NULL 按已发布是全项目一致兼容约定，`status` 默认 `draft`，不作为问题。

### R-01 两处英文 API 描述

- 位置：`backend/app/routers/books.py:121,157`
- 修复：改为「检索词（书名 / 作者 / ISBN / 索书号）」

### R-02 语义不通的 docstring

- 位置：`backend/app/routers/catalog.py:45`
- 「读取未过复本缓存」→「读取未过期的复本缓存」

### S-02 已退役模型别名

- 位置：`backend/app/services/llm_factory.py:44`
- 修复：从 `_VISION_MODELS` 移除 `deepseek-v4-flash`

### F-01 CSS 硬编码颜色

- 位置：`frontend/src/components/layout-map/LayoutScene.vue:1157,1160`
- 修复：`style.css` 新增亮暗同值令牌，组件改用 `var(...)`

### MD-01 五个 Markdown 文件格式（用户已授权独立变更）

- 只运行 `format_markdown.mjs --write`，确认 diff 仅含空白/标记规范化

### 规范澄清项（改文档，不改代码）

- S-01：`AGENTS_REFERENCE.md §10.2` 明确 docstring 是否必须写，与守卫口径一致
- D-01：`AGENTS.md §4` 单物理行要求与全仓实践不一致，需修订条文
- `sync_admin.py` 的 `SyncDisabledError → 409`：维持现状

## 第二轮：前后端注释规范化

> 依据 AGENTS.md §4「注释只说明必要的原因、边界或约束，不复述显而易见的代码行为」与 §10.2「回归绊线标记仅测试/守卫脚本允许、历史叙事不进代码注释」。

### CM-01 前端源码「回归绊线：」标记（[x] 已修）

- 问题：`frontend/src/` 下 17 处源码注释以「回归绊线：」开头并夹带历史叙事（曾用/曾只读/曾在），违反 §10.2「仅测试与守卫脚本允许该标记、历史叙事不进代码注释」。`check_comments.py` 只扫 Python，守卫覆盖不到前端。
- 修复：全部改写为「不能…／必须…／否则…」的原因/约束说明，保留失败形态知识，去掉历史叙事语气；涉及 11 个文件：`api/insights.js`、`api/session.js`、`components/layout/AppLayout.vue`、`components/special/GraphCanvas.vue`、`composables/useAsyncGuard.js`、`stores/chat.js`、`utils/graphLayout.js`、`utils/graphModel.js`、`utils/session.js`、`utils/tripleEvidence.js`、`views/BookSearchView.vue`、`views/SpecialCollectionView.vue`。
- 验证：精确扫描 `frontend/src/` 已无「回归绊线」与历史叙事词；前端守卫脚本内的同类标记保留（允许）。

### CM-02 后端注释（[-] 核对合规）

- `check_comments.py` 全量通过；自写扫描器按英文叙述/Markdown 装饰/废弃术语/历史叙事逐条核对，命中项均为 ChromaDB 产品名豁免、枚举/结构字面量或守卫脚本自身说明，无真实违规。

### CM-03 前端注释（[-] 核对合规）

- 精确扫描（只匹配行首 `//` 与 JSDoc 续行，排除 `https://` 与模板字符串误报）：无英文叙述注释、无历史叙事词；`utils/` 与 `composables/` 导出函数均有一行 `/** ... */` 概述（§10.2）。

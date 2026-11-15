# DeepSeek 全家桶 API 迁移设计：语音双引擎、附件双轨、OCR 与联网工具深度对齐

日期：2026-11-15
状态：已批准

## 1. 目标与范围

依据 DeepSeek 官方“全家桶应用 API”文档（构建 Chatbot、网页搜索与抓取、语音合成、语音识别、OCR、文件解析、Files API、联网工具、模型内容安全、Responses API），把项目使用的接口全面对齐到官方最新契约，并接入项目尚未使用的原生能力。

用户已确认的决策：

1. 语音采用双引擎：DeepSeek TTS/ASR 优先，浏览器 Web Speech 回退；TTS 走 WebSocket 流式合成。
2. 会话标题保留独立 LLM 生成，不迁移到原生 `title` 参数。
3. 附件解析双轨可配置：默认本地抽取，可切换 DeepSeek Files API。
4. 接入 OCR 工具 API（管理端知识库 PDF 导入）。
5. 服务端联网工具做两项深度对齐：搜索过程进过程时间线、多轮 `signature` 回传。
6. 新增依赖 `websockets>=14` 已获批准（后端 WS 桥接客户端与 uvicorn 服务端 WS 支持共用）。
7. 游客可用语音（按 IP 限流）；游客附件保持纯本地。

## 2. 现状与约束

- 对话走 Responses API（`POST {base}/responses`），模型 `deepseek-flash`，构建入口 `app/services/llm_factory.py`，扩展参数由 `DeepSeekChatOpenAI._get_request_payload` 追加。
- `safety_check`、拒答撤回（`token_reset` + `REFUSAL_ANSWER`）、服务端联网工具声明与 `url_citation` 来源转换已实现并有守卫测试 `tests/test_deepseek_api_alignment.py`。
- Search/Fetch 已直连 `POST {base}/v1/tools/search` 与 `POST {base}/v1/tools/fetch`（`app/services/search/deepseek_search.py`），端点集中在 `app/services/deepseek/endpoints.py`。
- 语音目前是浏览器 Web Speech API（`frontend/src/composables/useSpeech.js`），入口在 `ChatInput.vue`（ASR）与 `ChatBubble.vue`（TTS）。
- 附件在上传时本地抽取文本（`app/services/attachment_service.py`），原件存 `ATTACHMENT_STORAGE_DIR`，元数据在 `chat_attachments`；游客附件只在进程内存。
- 历史回放是纯文本：`agent_service._trim_history` 后逐条转 `HumanMessage`/`AIMessage`；`chat_messages` 无服务端工具 item 存储。
- 知识库 PDF 导入用 pypdf（`app/routers/knowledge.py` 调 `DocumentService.extract_text_from_pdf`）。
- uvicorn 为裸安装（无 `[standard]`），服务端 WebSocket 需要 `websockets` 或 `wsproto`。
- 全系统 UTC+8、SQLite 唯一数据库、加列必须走 `_run_migrations`、测试强制离线（`ONLINE_DATA_MODE=off`、`BOOK_DATA_SOURCE=db`、`DEEPSEEK_FETCH_ENABLED=0`）。
- Search/Fetch 按成功请求计费，维持不自动重试（AGENTS.md 既定约定，与官方“可重试”建议有意不同）。

## 3. P1：Search/Fetch 字段对齐

### 3.1 请求

- `app/utils/context.py` 新增 `current_question` ContextVar；chat 路由在回合开始时设置为本轮用户问题，回合结束清理。
- `search_web` 工具把 `ori_question` 传给 Provider（取不到时退回 `query`）；`DeepSeekSearchProvider.search` 签名增加可选 `ori_question`，其余 Provider 忽略。
- `localization` 不启用：需要传 IP，隐私考量，官方为可选字段。

### 3.2 响应

- `SearchResult` 增加 `site_icon: str = ""`、`rerank_score: float = 0.0`、`authority: int = -1`（-1 表示未知，与官方一致）字段；`_map_item` 补齐映射，非字符串降级为空串，数值字段非法时降级为默认值。
- 来源收集器条目带 `site_icon`；前端来源面板有图标则显示 favicon，无则维持现状。
- 排序维持 API 返回顺序（服务端已含重排），不在客户端按 `rerank_score` 重排。

### 3.3 不变项

- 端点、鉴权、`query` 128 字符截断、`count` 1–50 限界、`need_content` 开关、URL 形状校验、错误降级文案全部维持。
- 不自动重试；402/403/404/408/413/429/504 继续走 `SearchProviderError` 通用降级。

## 4. P2：语音双引擎

### 4.1 引擎选择与能力端点

- 新配置 `SPEECH_PROVIDER=auto|deepseek|browser`，默认 `auto`：有 `DEEPSEEK_API_KEY` 解析为 deepseek，否则 browser；显式 deepseek 但无 Key 时解析为 none 并记启动日志。
- 语音不受 `ONLINE_DATA_MODE` 闸门控制：它是对话模型能力而非在线数据，与 `LLM_PROVIDER` 解耦（Ollama 对话 + DeepSeek 语音合法）。
- 新端点 `GET /api/v1/speech/capabilities`（公开）返回 `{tts: "deepseek"|"browser"|"none", asr: 同}`。前端启动时取一次，`useSpeech.js` 据此分流；browser 路径原样保留。

### 4.2 TTS：WebSocket 流式桥接

- 新端点 `WS /api/v1/speech/tts`。浏览器 WS 无法携带 Authorization 头，首条消息必须是 `{type:"start", token, voice_id?}`：校验 JWT（复用现有认证工具），失败即关闭；`voice_id` 只接受 `stella`/`tide`，缺省用配置值。
- 后端用 `websockets` 连接 `wss://api.deepseek.com/v1/tools/tts?voice_id=…&format=pcm&filter_markdown=true`，请求头带 `Authorization: Bearer <Key>`。之后双向转发：前端 `{event:"text",text}`/`{event:"finish_text"}` 原样转发；上游二进制音频帧原样回传；上游 `{event:"finish",code,message}` 透传后关闭。
- 服务端强制限界：单会话累计 ≤10000 计费字符（汉字算 2、其余算 1）且文本总量 ≤64KiB，超限发错误并关闭；每用户（游客按 IP）同时 1 路桥接，重复连接拒绝；上游 429/503/504 转成可读错误事件。
- 空闲与时长：60 秒无文本上游会结束会话，桥接透传 `input_timeout`；前端负责在朗读完成后发 `finish_text`。
- 新配置 `DEEPSEEK_TTS_VOICE=stella|tide`，默认 `stella`。
- 前端新增 `utils/ttsPlayer.js`：WS 客户端 + Web Audio 播放。PCM 24kHz/16bit/单声道，按到达顺序用 `AudioBufferSourceNode` 调度无缝播放；`stopSpeaking()` 关闭 WS 与 AudioContext。发送前剥 `[参考 N]` 角标与代码块（Markdown 其余交给服务端 `filter_markdown`）。
- 朗读入口仍在回答完成后（`ChatBubble` 现有按钮）；流式合成降低首音频延迟，通道为将来“边生成边朗读”预留。
- TTS 播放不要求安全上下文（优于 Web Speech 的局域网限制）。

### 4.3 ASR：整段转写

- 新端点 `POST /api/v1/speech/asr`（multipart `file`）：校验文件头为 16 位 PCM WAV 或 Ogg Opus、≤8MiB；WAV 从头解析时长 ≤120 秒，Opus 只限界大小、时长由上游校验。代理到 `POST {base}/v1/tools/asr`，返回 `{text, duration_ms}`。上游错误映射为可读中文提示，不泄露配置项名。
- 前端新增 `utils/audioRecord.js`：`getUserMedia` + AudioContext 采集，重采样 16kHz 单声道，纯 JS 编码 16 位 PCM WAV（MediaRecorder 的 webm/opus 不被 API 接受，不用）。120 秒自动停止，录音时长实时显示。
- 交互：点击麦克风开始录音 → 点击停止 → “转写中” → 文本回填输入框。API 无流式，不提供边说边出字；browser 回退路径保留原有 interim 行为。
- 麦克风采集仍要求安全上下文（HTTPS/localhost）；非安全上下文 ASR 入口隐藏，与现状一致。

### 4.4 限流与计费边界

- 新限流桶 `SPEECH_LIMIT`（默认 10 分钟 30 次），登录按账号、游客按 IP（复用 `_guest_ip` 与 `TRUSTED_PROXY_IPS` 规则），与 ANALYSIS/ADMIN_AI 桶独立。ASR 与 TTS 共用该桶；TTS 桥接在 `start` 时计一次。
- 计费提示进 DEPLOY.md：TTS 3 元/万计费字符（限时 5 折）、ASR 0.78 元/小时（限时 5 折），汉字算 2 字符。
- 游客可用语音；游客附件不上传 DeepSeek（见 P3）。

### 4.5 前端改造面

- `useSpeech.js` 保持现有导出形状（`asrSupported`/`ttsSupported`/`listening`/`speaking`/`error`/`startListening`/`stopListening`/`speak`/`stopSpeaking`），内部按 capabilities 分流到 deepseek 或 browser 实现。
- `ChatInput.vue`/`ChatBubble.vue` 只适配新增状态（录音时长、转写中），不改布局契约。
- 新 API 模块 `api/speech.js`（capabilities、asr 上传、tts WS 地址）。

## 5. P3：附件双轨与 OCR

### 5.1 附件双轨

- 新配置 `ATTACHMENT_PARSER=local|deepseek`，默认 `local`；`DEEPSEEK_FILE_PURPOSE=text_recognition|rich_layout_recognition`，默认 `text_recognition`。deepseek 轨需要 Key，缺失时启动告警并按 local 运行。
- 本地抽取维持现状（上传时完成），作为兜底与游客路径。
- deepseek 轨在首次发送时上传 Files API：`POST {base}/files`，multipart 中 `purpose` 字段必须在 `file` 之前；带 `expires_after[anchor]=created_at`、`expires_after[seconds]=2592000`（30 天）。上传与解析同步完成（上游解析预算 120 秒，客户端超时 180 秒），放线程执行，超时按失败处理。
- `chat_attachments` 新列 `file_id`（String）与 `file_expires_at`（DateTime），走 `_run_migrations`。已有有效 `file_id` 直接复用，不重复上传。
- 发送时消息内容块用 `{"type":"input_file","file_id":…}` 替代抽取文本；上传/解析失败自动回退本地抽取文本并记日志，回合不失败。
- 历史回放维持现状：附件只在发送轮注入，不跨轮累积上下文。
- 删除会话时 best-effort `DELETE {base}/files/{file_id}`（失败只记日志，不阻断删除）。
- 图片附件不变：继续 base64 原生视觉块，不走 Files API。
- 游客附件保持纯本地（隐私与成本控制）。
- 风险验证点：LangChain 对 `input_file` 内容块的透传需实测；若被丢弃，在 `DeepSeekChatOpenAI._get_request_payload` 做最小补丁保留该块（与 reasoning 补丁同模式，挂载点失效必须告警）。

### 5.2 OCR 接入

- 新模块 `app/services/deepseek/ocr.py`：`POST {base}/v1/tools/ocr`，multipart `purpose` 在前、`file` 在后；识别期间服务端持续发换行保活，响应体直接按 JSON 解析；HTTP 200 但 body 含 `error` 时按失败处理。
- 输出按页拼接 `pages[].text`；剥离 `<｜ref｜>`/`<｜box｜>` 等特殊标记与坐标，得到纯文本；`finish_reason=length` 的页记日志提示不完整。
- 接入点：管理端知识库 PDF 导入（`app/routers/knowledge.py` 的 PDF 上传路径）。新配置 `KNOWLEDGE_OCR_PROVIDER=local|deepseek`，默认 `local`；deepseek 失败回退 pypdf 并记日志。受 `ADMIN_AI_LIMIT` 限流，仅管理员显式触发。
- 计费进 DEPLOY.md：1.5 元/千页，按成功页数计费。

## 6. P4：服务端联网工具深度对齐

### 6.1 搜索过程进时间线

- `web_search_call` 内容块由 LangChain 的 Responses 转换器原生透传，不扩展 `reasoning.py` 补丁：流式分片里直接带原始 item，`agent_service` 从分片 content 识别并转成现有 `tool_call` SSE 事件。工具名 `deepseek_web_search` / `deepseek_read_url`，动作摘要由 `action` 确定性生成（搜索词、URL、页内查找 `pattern`），上游 `completed` 映射为本地 `done`，其余按 `failed` 收口。进入 ChatProcess 时间线并随 `process_steps` 落库；原始返回绝不渲染。
- 前端 `utils/toolMeta.js` 新增独立的 `SERVER_TOOL_META`：两个服务端工具不在本地注册表，放进 `TOOL_META` 会破坏“键与注册表一致”的守卫。
- 引用发布维持现状（模型结束时 `url_citation` 转来源）。

### 6.2 多轮 signature 回传

- `chat_messages` 新 JSON 列 `server_tool_items`，走 `_run_migrations`。回合结束时把捕获的 `web_search_call` item 写库：剥掉流式聚合的临时 `index`，其余字段原样（含 `kind`、`signature`、`action`、`page`、`status`）；`signature` 只存库，不下发前端。
- 历史回放：带 item 的助手消息直接转成 `AIMessage(content=[*items, {"type": "text", "text": …}])`；LangChain 的 Responses 转换器把 `web_search_call` 块原生映射回出站 `input`（排在对应 assistant 消息之前），载荷用例证实往返一致，**零补丁**，不再需要 `additional_kwargs` + `_get_request_payload` 方案。
- **原生双向映射同时覆盖同轮与跨轮**：同轮多次模型运行之间不再需要重注入 item，原“同轮 item 不重注入”的已知边界已消除。
- 限界：只回传历史窗口内的 item，单次请求总数上限 20 条，超出丢弃最旧并记 info。回放按 `LLM_PROVIDER=deepseek` 门控 —— `ChatOllama` 等 Provider 的转换器不认该内容块，回放会直接失败。
- 无 `signature` 的 item（搜索/打开网页）同样原样回传，由服务端决定还原行为。

## 7. 配置与依赖清单

新增环境变量（`.env.example` 与 `config.py` 同步，键序一致）：

| 键                       | 默认               | 说明                                         |
| ------------------------ | ------------------ | -------------------------------------------- |
| `SPEECH_PROVIDER`        | `auto`             | `auto`/`deepseek`/`browser`                  |
| `DEEPSEEK_TTS_VOICE`     | `stella`           | `stella`/`tide`                              |
| `SPEECH_LIMIT`           | 30                 | 10 分钟窗口内语音请求次数                    |
| `ATTACHMENT_PARSER`      | `local`            | `local`/`deepseek`                           |
| `DEEPSEEK_FILE_PURPOSE`  | `text_recognition` | `text_recognition`/`rich_layout_recognition` |
| `KNOWLEDGE_OCR_PROVIDER` | `local`            | `local`/`deepseek`                           |

新增依赖：`websockets>=14`（TTS 桥接客户端；uvicorn 服务端 WS 支持自动启用）。

新增端点：`GET /api/v1/speech/capabilities`、`POST /api/v1/speech/asr`、`WS /api/v1/speech/tts`。

新增数据库列（全部走 `_run_migrations`）：`chat_attachments.file_id`、`chat_attachments.file_expires_at`、`chat_messages.server_tool_items`。

## 8. 明确不做

- 会话标题迁移原生 `title`：保留独立生成（用户决定；Ollama 兼容、不延迟流结束、风格可控）。
- `latest_reminder`：Responses API 不支持；现有 `get_current_datetime` 工具与生命周期块已覆盖同类需求。
- 图片搜索：服务端工具自带能力，无需代码。
- Files API 图片 `user_data` 上传：base64 视觉块已够用。
- Search `localization`：需传 IP，不启用。
- TTS 语速调节与中断续传：官方不支持。

## 9. 测试与验收

- 全部离线测试：httpx mock、WS 桥接用假上游、载荷快照断言（`purpose` 在 `file` 前、`input_file` 透传、item 插回位置与上限）、WAV 编码纯函数 node 守卫、限流与回退路径、迁移幂等。
- 守卫同步：`tests/test_deepseek_api_alignment.py` 扩展、`tests/test_search_providers.py` 新字段、`tests/test_attachments.py` 双轨契约、`check_docs.py --fix`、`check_comments.py`、前端 `npm run verify`。
- 浏览器实测：录音→转写→发送、朗读播放/停止、离线回退、附件双轨切换、服务端搜索时间线。
- 在线冒烟：实现完成后用真实 Key 对 TTS/ASR/OCR/Files 各跑一次（产生少量费用，执行前向用户确认）。
- 文档同步：AGENTS.md（语音契约、附件双轨、server items 双向映射与回传不变量）、backend/frontend README、DEPLOY.md（env、计费、排障）、`.env.example`。
- 提交前 `python start.py --check` 全绿；全仓格式化独立提交。

## 10. 风险与验证点

1. LangChain 透传：`input_file` 与 `web_search_call` 内容块均经原生双向映射，P3/P4 的载荷与事件用例已证实，未加补丁。升级 `langchain-openai` 必须重跑 `tests/test_server_web_tools.py` 与附件的载荷用例；真出现丢弃再按最小补丁处理，补丁挂载点失效必须告警，不得静默成功。
2. WS 桥接生命周期：客户端断开必须关闭上游连接，避免悬挂会话占用账号 50 并发额度；桥接纳入 `task_tracker` 或连接级 finally 清理。
3. ASR 音频格式：浏览器重采样质量与 WAV 头正确性用纯函数测试锁住；真机麦克风只能人工验证。
4. Files API 解析延迟：上游解析预算 120 秒，客户端超时 180 秒，发送路径要有超时与回退，不能让回合挂死。
5. signature 存储体积：加密网页 blob 可能较大，20 条上限与历史窗口共同限界；观察库体积。
6. 计费面扩大：TTS/ASR/OCR/Files 均按量计费，全部有开关、限流与管理员/登录边界；默认配置不产生新费用（语音 auto 在有 Key 时启用，属用户已批准行为）。

## 附录 A：P1 终审遗留事项（后续阶段承接）

以下事项在 P1 终审中分诊为延迟处理，触碰对应区域时顺带修复，不单独开提交：

1. `ChatBubble.vue` 来源图标：`site_icon` 走 `safeExternalUrl` 过滤（与相邻 `externalUrl` 一致）；`hideSourceIcon` 的内联 `style.display` 改为失败 URL 集合；`.source-icon` 的 `flex-shrink: 0` 改为与相邻一致的 `flex: 0 0 auto`。
2. `test_chat_streaming.py::test_route_sets_current_question_for_whole_turn` 末行 `current_question.get() == ""` 是恒真断言（测试线程与请求上下文不同份）：删除或改为在桩内观测 reset 前值。实质覆盖由 during/tail 断言承担。
3. 当 `rerank_score`/`authority` 出现消费方时：映射处加 `math.isfinite` 限界；决定 `authority: 3.0` 映射为 3 还是 -1；补多结果 `site_icon` 逐条断言与 `_float`/`_int` bool 分支用例。
4. `ori_question` 截断无日志、bocha/baidu/searxng docstring 不重复基类契约、favicon 直连第三方（已批准取舍）、server 模式来源无图标（模式固有）：维持现状，不再议。

## 附录 B：P2 终审遗留事项（后续阶段承接）

1. P3 触碰 ASR/附件上传时顺带：补 `httpx.HTTPError` 连接失败用例；`test_speech_tts.py` 加 `_active` autouse 重置 fixture；`aria-pressed` 与转写态对齐；DEPLOY 503 排障文案改为字面串；`api/speech.js` 的 capabilities 失败时清 memo 允许重试。
2. 真机出现无声再补 `AudioContext.resume()`（不预防性加）；`verify_audio.mjs` 剩余断言收进函数体切片；`onResult` 移出转写 try 块；`stopListening` JSDoc 精度；发送取消的 AbortController（收益不抵改动面，暂缓）。
3. `billingChars` 前后端双份实现：在 `tts.py` 常量旁注释指明前端副本位置（`utils/audioRecord.js`），改口径时同步。
4. `check_docs.py` 路由计数依赖“N 个模块，M 个端点”相邻写法：把该模板约束补进 AGENTS §10.4 自我约束清单。
5. 人工门禁：真实录音→ASR、TTS 实际播放、browser 回退、局域网 HTTP 门控需真机验证；付费在线冒烟（TTS/ASR/OCR/Files）执行前须经用户确认。免费 UI 路径已于 2026-11-15 验证通过（capabilities、入口显隐、流式回答、朗读按钮、麦克风错误提示）。

## 附录 C：P3 终审遗留事项（P4 与收尾承接）

1. P4 顺带：远端删除改 `asyncio.gather` + Semaphore(5)；`cleanup_orphans` 对带 `file_id` 的行清远端或在 docstring 注明 30 天 TTL 依赖；附件上传窗口加进度帧（P4 改流式事件时）；DEPLOY:748 与规格 §10 风险条目的“120 秒”改“上游解析预算 120 秒，客户端 180 秒”；backend/README:786 补“会话存在性校验之后”前置条件。
2. 文档精度（下次触碰时）：AGENTS 路由计数描述补“N 个路由模块”也命中；§5.6“图片走原生块，文档走抽取文本”加双轨限定；`deepseek/__init__` docstring 收窄“部分子模块”并补 OCR；Files 计费句收窄为“按解析页数计费”（成功页口径以控制台为准）。
3. OCR 加固（pypdf 回退已兜底）：4xx/5xx 文案拆分；`finish_reason=length` 与保活换行用例；非 dict 页记日志；配额测试显式 patch OCR 入口保证离线。
4. 冒烟基线四项：`expires_at` 类型/单位、OCR `pages[].text` 与标记字形（全角/ASCII）、重传是否替代旧 `file_id`、Files 对 `application/octet-stream` 的接受度。`input_file` 载荷级回归锁已就位，升级 `langchain-openai` 必跑。
5. P2 附录 B 未承接项继续有效（ASR 连接失败用例、`_active` fixture、aria-pressed、capabilities memo 等）。

## 附录 D：P4 终审遗留与最终验收清单

代码侧延迟项（后续维护顺手处理）：

1. 流式侧 `web_search_call` 按 `id` 去重（当前版本实证 `.done` 只发一次；升级防护）。
2. `get_messages` 加 `defer(ChatMessage.server_tool_items)` 避免整列 blob 读出即丢。
3. 同轮多次模型运行的 mock SSE 用例（与跨轮载荷用例合并成一个后续任务）。
4. `backend/README.md` 的 `chat_messages` 列序与模型对齐（既有错位）。

最终验收（需真实 Key，执行前经用户确认费用；结论写回本附录）：

1. **服务端联网两轮往返（P4 核心验收）**：server 模式下第一轮发起搜索/阅读链接，第二轮追问并要求引用上一轮内容——确认两轮均 200、回放 input 未被上游拒绝（无 `item not found` 类 400）。
2. **同轮映射**：一轮内多次模型运行（深度思考搜索的搜索→打开→回答），确认时间线出现多个服务端步骤。
3. **TTS→ASR 回环**：短文本 TTS 合成 WAV，喂给 ASR 转写，确认文本近似还原（同时验证 WAV 采集格式被接受）。
4. **Files**：上传一页 PDF，确认 `expires_at` 类型/单位、`application/octet-stream` 被接受、`file_id` 回传后第二轮仍可引用。
5. **OCR**：识别同一 PDF，确认 `pages[].text` 形状、标记字形（全角 U+FF5C vs ASCII）与 `finish_reason`。
6. 记录各接口实际计费与耗时，作为 DEPLOY 基线的第一组实测数据。

### 附录 D.1：在线验收结果（2026-11-15，真实 Key，server 模式）

- **服务端联网两轮**：第一轮 14.5s / 200，时间线 3 个 tool_call（2 次 `deep_search` 完成 + 本地工具），回答带引用；第二轮（关闭联网、不声明工具）1.9s / 200，回放 item 未被上游拒绝、无 error 帧。`chat_messages.server_tool_items` 落库 2 条 `deep_search` item。
- **read_link**：含 URL 的消息走 `deep_search` 的 `open_page`（强制思考 + 声明 `deepseek_web_search` 时官方语义不触发 `read_link`），随后追问 200。`read_link` 的 `signature` 回传在本配置下不可达，由载荷级用例锁定机制。
- **Files**：单页 PDF 上传 10.5s；返回 `expires_at` 为 Unix 秒（约 30 天）；`application/octet-stream` 被接受；`file_id` 经原生 `input_file` 引用 1.1s 正确总结文档内容；`DELETE /files/{id}` 成功。
- **OCR**：首次调用瞬时返回空页（OcrError），重试 10.7s 识别出正确文字，`finish_reason=stop`；`text_recognition` 响应不含标记。
- **TTS → ASR 回环**：TTS 合成 3.32 秒 24kHz PCM（finish=success）；同一音频经 ASR 转写为“上海今天多云，气温22°。”（200，`duration_ms=3320`）。
- **过程中发现并修复的真实缺陷**：TTS 桥接 drain 段对 websockets 16 的 `ClientConnection` 使用 `anext()`（不存在），离线假上游的 `__aiter__` 掩盖了不匹配——改为 `recv()`，并补真实回环上游用例与变异验证（提交 `a2257c1`、`ebacaf5`）。
- 服务端日志无 WARNING/ERROR（除启动时的演示安全边界提示）；计费以控制台账单为准（SSE 不透传 usage）。
- 待办：`tests/test_speech_tts.py` 一处既有 docstring 仍写“只能 recv”，与 `ClientConnection` 实际行为（支持 `async for`、缺 `__anext__`）不符，下次触碰时修正。

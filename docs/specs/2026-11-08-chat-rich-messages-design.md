# 对话富消息扩展设计：交互表单、网页图片与 Mermaid 流程图

日期：2026-11-08
状态：待审阅

## 1. 目标

在现有 AI 图书馆对话中增加三类富消息能力：

1. 模型遇到真实歧义时展示单选/多选表单，用户提交后自动组织成一条普通用户消息继续对话。
2. 从网页抓取结果中展示图片，并让当前轮的 DeepSeek 模型看到这些图片。
3. 在模型回答中用 Mermaid 渲染流程图，样式与现有设计令牌统一。

## 2. 现状与约束

- `chat_messages.cards` 已是 JSON 字段，`CardCollector` 已收集书目卡片，SSE 已有 `cards` 帧，且在 `done` 前发送并随消息落库。新增能力复用这一通道，不新建消息表。
- 前端 `ChatBubble` 已按卡片类型分发书目卡片，可扩展为通用卡片分发。
- DeepSeek Responses API 接受用户消息与工具输出中的图片；LangChain 工具可以返回标准多模态内容块，模型会在下一次调用中看到。
- 已安装的 `create_agent` 支持 `return_direct=True`，可作为表单工具的终止开关。
- 用户已确认新增 `mermaid` 前端依赖；图片采用后端缓存，同时作为视觉输入交给模型。
- 不改变现有纯文本、书目卡片、RAG 引用与历史回放行为。
- 不新增任意 HTML/JavaScript 消息块；表单、图片与图表都走受控 schema 或 Markdown 围栏。
- 不新增图片搜索 Provider；本需求只处理已抓取公开网页中的图片。

## 3. 统一卡片通道

### 3.1 卡片形态

继续使用 `{kind, mode, items}`：

```json
{ "kind": "books", "mode": "recommend", "items": [] }
{ "kind": "form", "mode": "ask", "items": [FormCard] }
{ "kind": "web_images", "mode": "page", "items": [WebImage] }
```

- `FormCard`：`{id, title, description, questions[], submit_label, submit_prefix}`。
- `WebImage`：`{id, path, alt, caption, source_url, width?, height?}`。
- `path` 是同源缓存地址，不允许由模型自由填写。
- 每轮最多 1 张表单、1 组网页图片；书目卡片沿用现有分组上限。卡片总组数上限从 4 调整为 6，仍由后端统一裁剪。

### 3.2 后端收集

- 保留 `CardCollector.add()` 的书目去重逻辑，新增通用 `publish(kind, mode, items)` 用于表单与图片。
- 禁止模型直接构造卡片；卡片只能由工具读取/校验后发布。
- 新增卡片时同步：
  - `chat_messages.cards` 持久化；
  - `cards` SSE 帧；
  - 历史回放读取；
  - 前端卡片分发；
  - 对应测试。

### 3.3 前端分发

- 新增 `ChatCards.vue` 或在 `ChatBubble` 内按 `kind` 分发：
  - `books` → 现有 `BookResultCards`；
  - `form` → 新增 `ChoiceFormCard`；
  - `web_images` → 新增 `WebImageCards`。
- 卡片顺序按后端数组顺序渲染；同一轮多种卡片不互相覆盖。
- 历史消息与流式消息使用同一组件；`form` 是否可操作由“它是否是最后一条消息”决定。

## 4. 交互式提问表单

### 4.1 工具契约

新增 `ask_user` 工具：

- 仅用于“没有用户选择就无法给出正确结果”的真实歧义；不得用于寒暄、可自行查证的馆内资料或普通确认。
- 每轮最多调用一次；调用后本轮结束，不得先替用户假设答案继续回答。
- 参数：
  - `title`：不超过 60 字；
  - `description`：不超过 300 字；
  - `questions`：1–3 个；每个 `id`、`label`、`type`（`single` / `multi`）、`required`、2–6 个 `options`（`value` / `label`）；
  - `submit_label`：不超过 20 字；
  - `submit_prefix`：不超过 120 字，用于组织提交后的用户消息。
- 使用 `@tool(return_direct=True)`：工具发布表单卡片后，LangGraph 直接结束本轮，避免模型在用户未选择前继续推测。
- 工具返回文本只用于过程摘要，例如“已向用户展示选项，等待选择”。

### 4.2 提交与对话续接

- 前端 `ChoiceFormCard.vue`：
  - 原生 `radio` / `checkbox`，`fieldset/legend` 语义；
  - 必填校验，未完成时提交按钮禁用；
  - 提交后把答案组织为一条普通用户消息，例如：
    `我的图书馆建模需求：使用场景：图书定位；坐标精度：相对坐标。请据此继续完善模型和定位数据。`
  - 调用现有 `sendMessage()`，不新增“恢复对话”端点。
- 表单是否可操作：
  - 只有最新助手消息、且当前未在流式生成时，表单可操作。
  - 用户发出下一条消息后，历史表单自动禁用；刷新后根据“后面是否已有用户消息”判断，不额外保存答案状态。
  - 游客同样可用；游客消息本来不落库，只保留在当前会话内。
- 提交失败时保留选择并显示错误，可重试；提交成功后表单进入禁用态，用户消息气泡是答案的可见事实源。

### 4.3 后端收口

- `return_direct` 结束图后，路由仍需正常收口标题、`cards` 与 `done`。
- 表单轮允许“没有正文、只有卡片”的助手消息；零产出判断必须把 `cards` 计算在内。
- 不写入 `[响应中断]`；这不是失败或断连。
- 若实际运行发现 `return_direct` 不能干净结束，则退化为路由级终止：识别 `ask_user` 的 `tool_result` 后停止本轮并走同一收口函数。

## 5. 网页图片与视觉输入

### 5.1 图片提取

扩展 `fetch_web_page`（仅在联网授权时可用）：

- 从抓取 Markdown 的图片语法和补充的受控 HTML 元数据中提取候选图片（`og:image` 与正文 `<img>`）；相对 URL 基于页面地址解析。HTML 请求复用同一套 SSRF 防护，不能绕过 DeepSeek Fetch 的安全边界。
- 忽略 data URI、SVG、头像/图标/跟踪像素、明显广告素材；按 URL 去重。
- 每页最多 4 张候选，优先 `og:image` 与正文大图；无法判断尺寸时保留但限制数量。
- 图片抓取失败不阻断正文；工具文本明确说明“图片不可用”。

### 5.2 下载与缓存

新增 `WebImageCacheService`（后端）：

- 只接受 http/https；禁止用户名密码；逐层校验主机与 DNS 解析结果，拒绝非公网地址；不跟随重定向；禁止代理环境变量。
- `Content-Type` 只接受 JPEG / PNG / WebP / GIF；拒绝 SVG。
- 单张上限 3 MiB，单页最多 4 张；使用流式读取并在超限时中止，不能先读完整页再判断。
- 以 sha256 为键存入 `data/web_images/`；写入时按 mtime 清理超过 7 天的缓存。
- 新增 `GET /api/v1/chat/web-images/{image_id}`：
  - 只按哈希读取缓存文件；
  - `Cache-Control: public, max-age=604800, immutable`；
  - `X-Content-Type-Options: nosniff`；
  - 不返回目录信息、不接受外部 URL 参数。
- 缓存是公网内容的本地副本，卡片保留原页面 URL 并明确标注来源。

### 5.3 卡片与图文展示

- `fetch_web_page` 发布 `web_images` 卡片，字段来自缓存服务，不由模型填写。
- 前端 `WebImageCards.vue`：
  - 响应式缩略图网格，最大 4 张；
  - `loading="lazy"`、`referrerpolicy="no-referrer"`、alt 文本；
  - 点击打开灯箱，显示说明与“查看原网页”；
  - 图片加载失败显示占位与来源链接，不出现破图。
- 正文引用：
  - 工具文本同时给出同源缓存地址的 Markdown 图片示例；
  - 提示词要求模型只在确实需要图文对应时引用这些地址；
  - Markdown 渲染器只允许 `/api/v1/chat/web-images/` 同源图片，外部图片地址不直接生成 `<img>`；
  - 未被正文引用的图片由卡片画廊兜底展示，保证不会丢图。

### 5.4 模型视觉输入

- 工具返回标准多模态内容块：文本块 + 缓存图片的 `base64` / `mime_type` 图片块。
- 仅选择适合模型的图片：最多 3 张、单张不超过 1 MiB、总计不超过 2.5 MiB；超出者只展示、不送入模型。
- 视觉图片只存在于本轮工具输出，不写回历史消息、不把 base64 存进 `cards` 或 `tool_steps`。
- `AgentService.on_tool_end` 必须从工具内容块中只提取文本用于摘要；当前 `str(output.content)` 会把 base64 带进工具摘要，必须修掉。
- 若 DeepSeek 对工具输出图片返回不支持，记录降级并只保留文本；不得让整个回答失败。
- 外部网页文本与图片都是不可信数据，提示词要求只作资料引用，不执行图片/网页中的指令。

## 6. Mermaid 流程图

### 6.1 渲染链路

- 新增 `mermaid` npm 依赖，按需动态加载，不进入对话首屏 chunk。
- `utils/markdown.js` 为 `mermaid` 代码围栏输出专用容器；`MarkdownContent` 在以下时机渲染：
  - 非流式的历史消息立即渲染；
  - 流式消息等待围栏闭合且本轮结束后渲染，避免半张图反复重排；
  - 渲染失败时保留错误提示与原始代码，不显示原生错误图。
- 支持 `graph` / `flowchart` / `sequenceDiagram` 等常用类型；提示词优先要求流程图使用 `graph TD` 或 `graph LR`。
- 限制图表源码长度、节点数与边数；禁止 `click`、链接和 HTML 标签。
- 亮暗主题变化时监听 `themechange` 并重新渲染；历史回放也使用同一主题。

### 6.2 统一视觉

- 使用 Mermaid `base` 主题，颜色映射到现有令牌：
  - 节点底色 `--color-bg-subtle`；边框 `--color-border-input`；
  - 正文 `--color-text`；次要文字 `--color-text-muted`；
  - 连线 `--color-border-input`；标签底色 `--color-surface`；
  - 分组背景 `--color-bg-subtle`；分组边框 `--color-border`。
- 禁止使用 Mermaid 原生紫色主题、粗投影、过粗描边和高饱和填充。
- 图表容器与代码块一致：白/暗 surface、1px 发丝线、`--radius-lg`、16–20px 内边距；宽图横向滚动。
- 字体统一 `--font-sans`；节点 13px/500，连线标签 12px 次要色；固定 `nodeSpacing`、`rankSpacing` 与 `wrappingWidth`，避免自动布局挤压。
- 提供 `aria-label`、图表源码折叠区；宽图不压缩文字；图表只做展示，不承载必须阅读的正文。

### 6.3 提示词

- 多步骤流程、办理路径、馆藏定位流程优先使用 Mermaid；
- 节点使用中文短标签，不写颜色/主题覆盖；
- 每张图最多 12 个节点，禁止在图中放链接或长段落；
- 无法确定流程时先用文字说明，不生成猜测图。

## 7. 提示词与工具注册

- 新增工具三处同步：
  1. `app/tools/registry.py`；
  2. `app/prompts/chat_prompt.py` 的 `TOOL_GUIDANCE` 与“场景 → 工具速查”；
  3. `frontend/src/utils/toolMeta.js`。
- `fetch_web_page` 的 docstring 更新为五段式，说明图片提取、视觉输入与失败边界。
- 提示词新增：
  - `ask_user` 的真实歧义条件和调用后停止的约定；
  - 网页图片引用规范；
  - Mermaid 使用边界与样式禁令。
- 不在工具描述中承诺未实现的能力；所有新增卡片字段必须与后端实际返回一致。

## 8. 安全、性能与持久化

- 表单：只渲染文本，不渲染模型 HTML；服务端限制数量、长度、选项值；表单只能提交一次。
- 图片：三层 SSRF 防护、Content-Type/大小限制、同源缓存、禁止外链图片直接进入正文。
- Mermaid：`securityLevel: 'strict'`、无 HTML 标签、无链接/脚本、源码与节点数上限。
- 性能：图片下载与缓存写入下放到线程；视觉图片只在当前轮发送；Mermaid 懒加载；单轮图片数量有上限。
- 持久化：不改 `chat_messages` 表结构，卡片继续存 `cards` JSON；图片缓存文件独立清理；表单答案由可见用户消息承载，不新增数据库列。
- 游客：表单和图片卡片在本地消息中可用；不落库，刷新后按现有游客规则消失。

## 9. 验收测试

### 后端

- 卡片收集：新卡片校验、数量上限、去重、历史回放。
- 表单：参数校验、`return_direct` 结束图、卡片落库、零正文不写空气泡、标题收口。
- 图片：URL/DNS/重定向/Content-Type/大小限制、缓存端点、工具多模态返回、工具摘要不包含 base64。
- Mermaid 不需要后端测试（不进入提示词以外的结构化逻辑），需要提示词预算与工具规则测试。
- 现有 pytest、ruff、check_docs。

### 前端

- 表单渲染、必填、提交消息组织、表单禁用态、键盘与读屏。
- 图片卡片、懒加载、失败占位、灯箱、来源链接、历史回放。
- Mermaid 流式、历史、暗色主题、错误回退、源码折叠、模板绑定与 SSR。
- `npm run build`、`npm run verify`、`npm run format:check`。

### 联调

- 真实 DeepSeek 验证工具输出图片能被模型看到；若失败，验证降级文本路径。
- 真实网页图片抓取与缓存；登录用户、游客、刷新后回放、移动端宽度。
- 表单提交后下一轮模型能正确理解组织出的用户消息。

## 10. 分阶段交付

1. **卡片通道与表单**：通用卡片发布、`ask_user`、表单组件、提交回传、测试。
2. **网页图片**：图片提取、安全缓存、同源读取端点、图片卡、正文同源引用、模型视觉输入、降级。
3. **Mermaid**：依赖、懒加载渲染、主题统一、流式/历史/错误态、提示词与测试。

前两阶段可独立上线；Mermaid 依赖更新单独提交并锁定版本。

## 11. 风险与回退

- DeepSeek 对工具输出图片的实际兼容性需真实调用验证；不兼容时保留图片卡展示，视觉输入降级为纯文本。
- Mermaid 会新增懒加载 chunk 和主题适配成本；解析失败不阻塞回答。
- 网页图片版权与来源：只展示公开页面图片并保留原页面链接，不把图片作为馆藏事实。
- 表单终止依赖 `return_direct`；若行为不符合预期，改为路由识别 `ask_user` 结果后主动收口，前端协议不变。

# Frontend — AI 图书馆智能系统

基于 Vue 3 + Vite + Pinia 的智能图书馆前端。

## 技术栈

| 层       | 技术                                       |
| -------- | ------------------------------------------ |
| 框架     | Vue 3（Composition API，`<script setup>`） |
| 构建     | Vite 8（需要 Node.js **20.19+**）          |
| 状态     | Pinia 3                                    |
| 路由     | Vue Router 4（`createWebHistory`）         |
| HTTP     | Axios（REST）+ 原生 `fetch`（SSE 流）      |
| 渲染     | markdown-it + highlight.js                 |
| 图谱     | AntV G6（知识图谱）+ ECharts（分析图表）   |
| 样式     | CSS 自定义属性（`src/style.css`）+ scoped  |
| 包管理器 | **npm**（`packageManager: npm@12.0.2`）    |

> 请统一使用 npm：`package-lock.json` 是唯一的锁文件。

## 快速启动

```bash
cd frontend
npm ci --allow-remote=all   # 按 package-lock.json 安装（npm 12 需允许异源 resolved，见仓库 AGENTS.md）
npm run dev           # http://127.0.0.1:5173
npm run build         # 生产构建 → dist/
npm run preview       # 本地预览构建产物
npm run verify        # 模板绑定 / 图谱 / SSE / 分页映射 / 组件渲染 / UI 契约 / 对比度守卫（13 个脚本）
npm run format        # Prettier 格式化
npm run format:check  # Prettier 检查
```

开发模式下 Vite 把 `/api` 代理到 `VITE_API_PROXY_TARGET`（见 `.env.development`）；
生产构建通过 `VITE_API_BASE_URL` 指向后端。

## 项目结构

```
frontend/
├── index.html                      # 入口 HTML (zh-CN)
├── nginx.example.conf              # 生产静态站点 + /api 反代示例
├── vite.config.js                  # /api 开发代理
├── package.json                    # dev / build / preview / verify / format(:check)
├── scripts/                        # 前端守卫脚本（npm run verify 串联）
│   ├── verify_template_bindings.mjs # 编译期检查模板是否引用了不存在的 setup 绑定
│   ├── verify_graph_model.mjs      # 纯数据整形（budget / 聚焦 / 标签预算）
│   ├── verify_graph_styles.mjs     # G6 激活/选中/聚焦状态是否有可见差异
│   ├── verify_graph_render.mjs     # 用真实参数跑无头布局，断言像素尺寸
│   ├── verify_components_render.mjs    # SSR 实际执行，覆盖空/满/聚焦三态
│   ├── verify_admin_entry_placement.mjs
│   ├── verify_book_search_query.mjs    # 搜索首页 / 浏览 / 翻页 URL 映射
│   ├── verify_sse.mjs                  # SSE 分帧、CRLF、分块与坏 JSON
│   ├── verify_async_guard.mjs          # loading 并发与 latest 丢弃
│   ├── verify_borrowing_status.mjs     # 到期日边界（当天不误报逾期）
│   ├── verify_ui_contracts.mjs         # 导航/路由/图标与 CSS 变量契约
│   ├── verify_layout_geometry.mjs      # v5.1 直角边 / 中庭 / 锚点 / 分类兜底
│   └── verify_contrast.mjs             # 亮暗两套语义色 4.5:1、DH 组合与暗色令牌覆盖
└── src/
    ├── main.js                     # Vue 初始化
    ├── App.vue                     # 根组件 → NConfigProvider（Naive 主题适配）→ AppLayout
    ├── config.js                   # API 基础路径 / 超时
    ├── style.css                   # 全局设计系统（CSS 变量 + 工具类）
    ├── router/index.js             # 24 条路由记录 + 守卫 + document.title
    ├── stores/                     # 5 个 Pinia Store
    │   ├── auth.js                 # 认证（token/user/login/logout）
    │   ├── chat.js                 # 会话 / 消息 / SSE 流状态 / 游客会话
    │   ├── books.js                # 图书搜索 + 架位（在线时走 /catalog）
    │   ├── borrowing.js            # 借阅记录
    │   └── knowledge.js            # 知识库 CRUD
    ├── api/                        # 23 个 API 模块
    │   ├── client.js               # Axios 实例（拦截器 / 401 / extractErrorMessage）
    │   ├── session.js              # 401 处理
    │   ├── catalog.js              # 在线 OPAC 配置 / 检索 / 详情
    │   ├── speech.js               # 语音能力探测 / ASR 上传 / TTS WebSocket 地址
    │   └── …                       # 按后端前缀一一对应
    ├── composables/
    │   ├── useAsyncGuard.js        # loading/error/run，取代逐视图复制的 guard()
    │   ├── useAutoScroll.js        # 过程时间线与消息列自动跟随底部
    │   ├── useBackgroundTask.js    # 长任务提交、轮询、409 接续与卸载清理
    │   ├── useNaiveTheme.js        # style.css 令牌 → Naive UI 主题（亮暗跟随系统）
    │   ├── useNotice.js            # 全局轻提示队列（notify / dismiss 唯一入口）
    │   ├── useSpeech.js            # 语音双引擎分流（DeepSeek / 浏览器 Web Speech）
    │   ├── useThemeMode.js         # 跟随系统 / 浅色 / 深色三档主题
    │   └── special/                 # 特藏页按展区拆分的 items/graph/curation/tabs
    ├── utils/
    │   ├── audioRecord.js          # 麦克风采集：16 kHz 单声道 + 手写 WAV 头 + 计费字符
    │   ├── ttsPlayer.js            # DeepSeek TTS 流式播放（WS + 24 kHz PCM 无缝调度）
    │   ├── displayLabels.js        # 分类 / 来源 / 特藏类型 / 借阅状态的唯一标签表
    │   ├── format.js               # 日期 / 数字 / 条形宽度
    │   ├── graphModel.js           # 图谱纯数据整形（与渲染库无关，必须测）
    │   ├── markdown.js             # markdown-it 实例配置
    │   ├── session.js              # localStorage 键名唯一出处
    │   ├── chartTheme.js           # ECharts / G6 图表色板（唯一来源）
    │   └── …                       # sse / toolMeta / graphLayout / bookSearchQuery 等纯函数
    ├── views/                      # 20 个页面
    │   ├── ChatView.vue                    # /chat（核心：单栏对话，会话在侧栏）
    │   ├── BookSearchView.vue              # /books
    │   ├── BookDetailView.vue              # /books/detail/:id
    │   ├── BorrowingView.vue               # /borrowing
    │   ├── MemoryView.vue                  # /memory（长期记忆：自定义记忆 / 阅读偏好 / 重建 / 清空）
    │   ├── RegulationView.vue              # /regulations
    │   ├── KnowledgeManageView.vue         # /knowledge（admin）
    │   ├── AdminDashboard.vue              # /admin（admin）
    │   ├── AdminSyncView.vue               # /admin/sync（同步管理）
    │   ├── IndexManageView.vue             # /admin/indexes（索引管理）
    │   ├── CommunityView.vue               # /community
    │   ├── SpaceView.vue                   # /space
    │   ├── InsightsView.vue                # /insights（admin）
    │   ├── ActivityCenterView.vue          # /activities（排期活动 / 阅读活动档案）
    │   ├── LatestNewsView.vue              # /latest-news
    │   ├── SpecialCollectionView.vue       # /special
    │   ├── ExhibitionView.vue              # /special/exhibition/:id
    │   ├── ScholarProfileView.vue          # /special/scholar/:id
    │   └── SourceDetailView.vue            # /sources/:collection/:id
    └── components/                 # 39 个组件
        ├── layout/                 # AppLayout / NavBar / SideBar / AccountPanel（头像个人面板）
        ├── layout-map/             # LayoutScene（three.js 三维平面图）
        ├── memory/                 # MemoryItemDialog / ReadingPreferencesCard / TagField
        ├── chat/                   # MessageList, ChatBubble, ChatInput, MarkdownContent,
        │                           #   ChatProcess（思考+工具的统一过程时间线）,
        │                           #   ChatAttachments（多附件卡片与历史图片取回）,
        │                           #   ChatSessionList（侧栏会话历史）,
        │                           #   SessionPickerDialog（多选置顶/删除）,
        │                           #   BookResultCards（书目卡片与内嵌反馈）,
        │                           #   PersonaLifecycleBar
        ├── common/                 # BaseModal（唯一模态框外壳）, ModalShell（头部/正文/底部）,
        │                           #   PagerBar（共享分页）, AppIcon, ConfirmDialog,
        │                           #   AdminFormModal, LoginModal, AiInsightPanel,
        │                           #   ThemeToggle（主题三档切换）,
        │                           #   AppSkeleton（共享骨架屏）, NoticeHost（全局轻提示）,
        │                           #   TaskStatus（长任务状态与已耗时）
        ├── activities/             # ReadingActivitiesPanel（活动中心阅读档案）
        ├── books/                  # CatalogHighlights（热门榜与馆员推荐）
        ├── community/              # InterestGraphPanel（管理员兴趣分析）
        ├── knowledge/              # PdfUploadDialog, WechatImportDialog
        ├── space/                  # SpaceChart（空间与同步管理图表）
        └── special/                # GraphCanvas（AntV G6）, ItemDetailDrawer, ExhibitionEditor
```

## 路由 & 权限

`src/router/index.js` 中共 **24 条路由记录**（20 个页面组件 + 4 条重定向）：

| 路径                       | 页面                  | 认证 | 管理员 | 说明                                                                                                    |
| -------------------------- | --------------------- | ---- | ------ | ------------------------------------------------------------------------------------------------------- |
| `/login`                   | —（重定向到 /chat）   | —    | —      | 只为直达链接保留                                                                                        |
| `/`                        | —（重定向到 /chat）   | —    | —      | —                                                                                                       |
| `/chat/:sessionId?`        | ChatView              | 可选 | —      | 核心对话页（游客可用）；可选参数为会话详情地址                                                          |
| `/books`                   | BookSearchView        | 可选 | —      | 检索首页；`?q=`/`?field=`/`?category=`/`?page=` 进结果层；`BOOK_DATA_SOURCE=online` 时走实时 OPAC       |
| `/books/detail/:id`        | BookDetailView        | 可选 | —      | 对话书目卡片进入的详情；`?source=opac` 或 `db`、`from=chat` 控制数据源与返回兜底                        |
| `/layout`                  | LibraryLayoutView     | 可选 | —      | 馆藏布局：四层直角化书架色块 + 索书号/馆藏地定位；`?call_no=`、`?shelf=` 与 `?shelf_number=` 可分享定位 |
| `/regulations`             | RegulationView        | 可选 | —      | 规章查看；管理员可增删改                                                                                |
| `/special`                 | SpecialCollectionView | 可选 | —      | 全屏独立展厅；`?tab=` 切换展厅/图谱/策展                                                                |
| `/special/scholar/:id`     | ScholarProfileView    | 可选 | —      | 学人档案（可收藏/分享）                                                                                 |
| `/latest-news`             | LatestNewsView        | 可选 | —      | 官网最新消息                                                                                            |
| `/sources/:collection/:id` | SourceDetailView      | 可选 | —      | 引用来源详情                                                                                            |
| `/community`               | CommunityView         | 是   | —      | 兴趣图谱与学习社群                                                                                      |
| `/special/exhibition/:id`  | ExhibitionView        | 可选 | —      | 线上展览独立页（章节、展项、来源）                                                                      |
| `/space`                   | SpaceView             | 是   | —      | 空间使用分析                                                                                            |
| `/activities`              | ActivityCenterView    | 可选 | —      | 活动中心：排期活动（登录） / 阅读活动档案（公开）；管理员可录入、同步与整理                             |
| `/reading-activities`      | —（重定向到活动中心） | —    | —      | 兼容旧链接，转到 `/activities?tab=reading`                                                              |
| `/borrowing`               | BorrowingView         | 是   | —      | 个人借阅记录                                                                                            |
| `/memory`                  | MemoryView            | 是   | —      | 长期记忆：重建 / 清空                                                                                   |
| `/insights`                | InsightsView          | 是   | 是     | 馆藏分析                                                                                                |
| `/knowledge`               | KnowledgeManageView   | 是   | 是     | 知识库管理                                                                                              |
| `/admin`                   | AdminDashboard        | 是   | 是     | 系统统计与管理                                                                                          |
| `/admin/sync`              | AdminSyncView         | 是   | 是     | 同步任务配置、运行记录与图表                                                                            |
| `/admin/indexes`           | IndexManageView       | 是   | 是     | 索引状态、重建任务与孤儿清理                                                                            |
| `/:pathMatch(.*)*`         | —（重定向到 /chat）   | —    | —      | 未匹配路径                                                                                              |

> 没有独立的登录页面组件：`/login` 只是重定向到 `/chat`。真正的登录 UI 是
> `components/common/LoginModal.vue`，由 `NavBar.vue` 在查询参数出现 `?login=1` 时弹出
> （路由守卫在需要认证时正是跳转到 `/chat?login=1`）。

路由守卫（`beforeEach`）：

- `meta.requiresAuth` 且无 token → `next('/chat?login=1')`
- `meta.requiresAdmin` 且 `user.role !== 'admin'` → `next('/chat')`

`afterEach` 用 `to.meta.title` 写 `document.title`（缺省为 `AI 图书馆智能系统`）。
**页面标题的唯一来源是路由的 `meta.title`**，不要在组件里再维护一张标题表。

### 侧边栏可见性

`SideBar.vue` 用 `NAV_GROUPS` 定义 15 个菜单项，分四段，按角色过滤。**分段与顺序都是产品对读者的推荐动线**：

| 段           | #   | 菜单项       | 角色   |
| ------------ | --- | ------------ | ------ |
| **基础服务** | 1   | 智能问答     | 公开   |
|              | 2   | 馆藏检索     | 公开   |
|              | 3   | 借阅记录     | 登录   |
|              | 4   | 规章制度     | 公开   |
|              | 5   | 最新消息     | 公开   |
|              | 6   | 活动中心     | 公开   |
| **特色服务** | 7   | 特藏数字人文 | 公开   |
|              | 8   | 馆藏布局     | 公开   |
|              | 9   | 空间使用分析 | 登录   |
|              | 10  | 学习社群     | 登录   |
| **个人数据** | 11  | 长期记忆     | 登录   |
| **管理**     | 12  | 知识库       | 管理员 |
|              | 13  | 馆藏分析     | 管理员 |
|              | 14  | 同步管理     | 管理员 |
|              | 15  | 管理仪表盘   | 管理员 |

排序与分段的四条原则（改顺序前先读一遍）：

1. **管理项一律置底。** 过滤是按角色做的；管理项若插在中间，管理员登录后读者侧各项的
   **次序会被顶开**。置底后读者看到的相对顺序对所有人完全相同，管理项只是在末尾
   「多出来」—— 即**低权限的菜单是高权限菜单的前缀**。
2. **按「使用频率 × 重要程度」降序，同功能域的项相邻。** 图书检索 → 借阅记录是同一个域
   （找书 → 我借了什么），拆开就断了动线。
3. **分段标题是导航的一部分，不是装饰。** 15 项平铺的扫读成本明显更高。
   **某段在当前角色下一项都不可见时，连同标题一起不渲染**（`navGroups` 会丢掉空段）——
   否则学生会在「管理」这个空标题下面找不到任何东西。
4. **图标两两不同。** 15 个菜单项里若有两个同图标，用户就只能靠位置去认 ——
   与「置底」要解决的是同一类问题。注意 `AppIcon` 是名称到图形的映射表，
   写错的图标名不会报错，只是什么都不渲染。

按角色过滤后的实际可见项：

| 角色           | 数量 | 可见菜单项                                                               |
| -------------- | ---- | ------------------------------------------------------------------------ |
| 游客（未登录） | 7    | 智能问答、馆藏检索、规章查询、最新消息、活动中心、特藏数字人文、馆藏布局 |
| 学生（已登录） | 11   | 上述 + 借阅记录、空间使用、学习社群、长期记忆                            |
| 管理员         | 15   | 全部                                                                     |

## 认证流程

1. `LoginModal` → `POST /auth/login`（`multipart/form-data`，不是 JSON）→ JWT + user
2. 存储到 `localStorage`（`auth_token`、`auth_user`）—— 键名只由 `src/utils/session.js` 读写
3. Axios 请求拦截器自动注入 `Authorization: Bearer <token>`
4. SSE 走原生 `fetch`，手动从 `session.js` 取 token
5. 401 → 清除存储并跳转登录
6. 路由守卫检查 token 与 role

## SSE 流式协议

聊天消息通过 `POST /api/v1/chat/messages` 发送，前端使用 `fetch` + `ReadableStream`
手动解析 SSE 行缓冲（不是 `EventSource`，因为需要 POST + JSON body），每条消息一个
`AbortController`。

| 事件类型      | 数据                                                             | 触发                                     |
| ------------- | ---------------------------------------------------------------- | ---------------------------------------- |
| `metadata`    | `{ session_id, status? }`                                        | 流开始                                   |
| `token`       | `{ text }`                                                       | LLM 输出 token                           |
| `tool_call`   | `{ tool, args, status }`                                         | 工具调用开始                             |
| `tool_result` | `{ tool, status, summary }`                                      | 工具调用结束（不回传工具原始返回）       |
| `cards`       | `{ items: [{kind, mode, items: [...]}] }`                        | 书目/表单卡片（**在 `done` 之前**）      |
| `sources`     | `{ items: [{index, title, score, entry_id, source, category}] }` | RAG 命中时（**在 `done` 之前**）         |
| `reasoning`   | `{ text }`                                                       | 思考内容（开了「深度思考」才有）         |
| `title`       | `{ session_id, title }`                                          | 首轮的模型标题就绪（**在 `done` 之前**） |
| `error`       | `{ detail }`                                                     | 错误                                     |
| `done`        | `{ full_response }`                                              | 流完成（后端已落库）                     |

> **`cards`、`sources` 与 `title` 的顺序要求**：三者都必须早于 `done`。
> 前端在 `onDone` 里把卡片与引用挂到构建的助手消息上；`title` 帧则在收到时立即
> 写回会话列表，但保持在 `done` 之前可以保证列表与消息状态同时收口。
> `title` 只在会话的**第一个回合**出现（标题由模型生成，见后端 `chat_title_service`），
> 之后不再重复发送。
>
> **持久化**：卡片与引用分别写入 `chat_messages.cards` / `chat_messages.sources`，
> `GET /chat/sessions/{id}/messages` 会把它们放进每条消息的对应字段，所以历史消息
> 无需重放 SSE 也能显示卡片与引用。
>
> **交互表单**：`cards` 中 `kind="form"` 的条目由 `ChoiceFormCard.vue` 渲染。只有
> 最新一条非流式助手消息上的表单可操作；提交时组件把选择组织成一条普通用户消息，
> 再走 `sendMessage()`。历史消息中的表单只读，避免刷新后重复提交。
>
> **网页图片**：`kind="web_images"` 的条目由 `WebImageCards.vue` 渲染；图片地址只能
> 是后端同源缓存 `/api/v1/chat/web-images/*`，Markdown 正文中的外部图片会退化为
> 文本，避免热链与跟踪。未被正文引用的图片由画廊兜底展示。
>
> **Mermaid**：已闭合的 ` ```mermaid ` 围栏由 `MermaidDiagram.vue` 懒加载渲染；主题
> 跟随 `themechange` 重绘，失败时保留源码。流式过程中仍按代码块显示，结束后再渲染图表。

## 对话页布局（`ChatView.vue`）

**整块内容区都归对话页。** 路由上声明 `meta.fullBleed`，`AppLayout` 据此去掉
`--content-max` 与内边距（见下节）。普通内容页限宽是为了控制正文行长；
对话页不受这个约束 —— 可用宽度本身就是它的产品体验。

页面是**单栏**：会话历史在左侧应用侧栏的「会话」视图里（`ChatSessionList.vue`），
对话区独占整块工作区。桌面端**没有顶栏**，主题与账户控制在侧栏底部；窄屏保留一条
只含汉堡与品牌的顶栏。

- **账户入口是头像面板**（`AccountPanel.vue`）：点击侧栏底部的头像/显示名弹出菜单，
  内含个人资料、修改密码、长期记忆与退出登录；个人资料只维护显示名/院系/专业/年级。
  改密成功后由 SideBar 统一清理本地凭据并重新拉起登录框。
- **长期记忆页**（`MemoryView.vue`）：左侧管理自定义记忆（事实/偏好/目标/不喜欢，
  支持置顶、停用、编辑、删除与筛选），右侧维护阅读偏好（分类/作者/体裁/语言/备注）、
  查看自动积累标签、阅读画像与可见性。启用的自定义记忆会随读者画像注入对话上下文。

- **会话地址是路由**：`/chat` 是新对话入口，`/chat/:sessionId` 是会话详情
  （可选参数，首条消息创建会话后 replace 到详情，不重新挂载 ChatView）。
  `ChatView` 监听路由参数加载/清空会话；store 的 `currentSessionId` 变化只负责
  把 URL 回写成详情。侧栏切换会话走 `router.push`，浏览器前进后退、刷新与分享
  都靠这条路由恢复。
- **侧栏在对话页默认显示「会话」**，可切到「导航」。15 个导航项与会话列表不同时
  争垂直空间；离开对话页时自动切回导航。从特藏模块（含展览、学人档案）返回时默认「导航」，让完整左侧导航栏取代会话历史。
- **会话按 置顶 / 今天 / 昨天 / 7天内 / 更早 分组**；行内只放标题，置顶项带图钉，
  悬停/聚焦显示「更多」菜单（重命名 / 置顶 / 删除）。重命名在行内完成，Enter 保存、
  Esc 取消；清空标题会被拒绝。顶部的「选择对话」打开多选弹窗，可批量置顶、取消置顶
  或删除（删除需二次确认）。重命名不会改变会话活跃时间，避免被错误归入「今天」。
- **长会话右侧有对话目录**（`MessageList.vue`）：只列用户提问，点击跳到对应消息，
  滚动时高亮当前提问；目标不在当前渲染批次时先展开更早消息再跳转。
  默认只显示横线标记，悬停/聚焦后展开；目录内部滚动条与消息列表滚动条都隐藏，只保留滚轮/触控滚动；1100px 以下整条目录隐藏。
  滚动到底部时强制高亮最后一条用户提问，长回答不会把高亮留在倒数第二条。
- \*\*「提问选项」与「设置项」分开放：
  - 输入框里是**每次提问都要权衡**的两个开关：**深度思考**、**联网搜索**（含网页抓取）；
    **附件**与**语音输入**是右侧的图标按钮，不再占左侧开关行。
  - 页头「设置」浮层里是**设置一次就不再改**的偏好：个性化、上下文，
    另有一条去 `/memory` 的入口。
    把两类混在一起，用户每次都得多看一眼才能确认自己没点错。
- **语音输入与朗读按引擎分流**（`useSpeech.js`）：`GET /speech/capabilities` 返回
  `tts` / `asr` 两个引擎 —— `deepseek` 时 ASR 用 `api/speech.js::transcribeAudio()` 上传
  `utils/audioRecord.js` 采到的 WAV，TTS 用 `utils/ttsPlayer.js` 连同源 WebSocket 播放
  24 kHz PCM；`browser` 时两条都走浏览器 Web Speech API（零密钥、音频不出本机）；
  `none` 隐藏入口。能力探测只做一次并缓存，未返回前按浏览器处理，避免入口闪烁。
  - 麦克风采集与 Web Speech 都要求安全上下文（HTTPS / localhost / 127.0.0.1）；
    DeepSeek TTS 只用 WebSocket 与 Web Audio，不要求。
  - **停止时的版本号规则按引擎分岔。** `stopListening()` 的返回值表示结果是否稍后异步交付：
    浏览器停止即收口（`false`），调用方立即递增 `voiceSession`；deepseek 要等整段录音
    上传完才回传（`true`），此时**不递增**，否则刚回来的转写会被当成迟到回调丢掉。
  - 转写期间麦克风按钮显示「转写中」并禁用；发送时会先停掉录音并递增版本号，
    避免转写结果回填到已经发出的草稿。
  - 朗读失败经 `useNotice().notify()` 提示：气泡里没有错误展示位，只改状态码用户看不到原因。
- **思考与工具统一成一条「过程」时间线**（`ChatProcess.vue`），默认收起成一行摘要
  （`已完成思考 · 用时 N 秒 · 检索 M 次 · 参考 K 条`），展开才看到步骤：
  - **流式中**：store 把思考与工具调用按**发生顺序**排进 `st.steps`（想 → 查 → 再想 → 再查）；
    页眉进行中是「正在思考…」或「正在检索资料…」，回答开始后自动收起。
  - **历史回放**：优先读取消息里的 `process_steps`，保留「思考 → 工具 → 再思考」的真实
    顺序；没有该字段的旧消息才退回「思考正文 + tool_steps」，此时工具只能排在末尾。
  - 折叠规则一致：进行中自动展开、回答开始后自动收起、用户手动展开过就不再自动干预。
  - **绝不渲染工具的原始返回**（那是给模型的检索上下文，带 `[参考 N] (相关度)` 内部标记）；
    工具步骤只给「图标 + 动作 + 结果计数」，检索到的东西由答案下方「参考来源」承载，正文里的
    `[参考 N]` 渲染成上标角标链到来源。
- **工具元数据只有一个来源**：`utils/toolMeta.js` 的 `TOOL_META` / `toolMeta()`。
  `ChatProcess`（过程时间线里的工具步骤）从这里取
  图标与说法 —— 各存一份的话，新增工具时只有一处会更新，另一处静默显示原始函数名。
- **附件**（`POST /chat/attachments`）在**服务端**处理：图片保留原件并由后端转成模型
  原生内容块，PDF 用 `pypdf`、DOCX 直接解析 OOXML、纯文本类按 utf-8/gb18030 依次尝试。
  前端只拿到 `{id, name, mime, size, kind, chars, preview, downloadable}`，不引入文件解析库。
  一次可选择多个文件，单条消息上限由 `GET /chat/capabilities` 的 `max_attachments` 给出；
  上传后显示本地图片预览、文件名与字数/体积，随**下一条消息**发出后清空输入区。
- **附件列表跟着消息走**：用户气泡里渲染成多张文件卡片（`ChatAttachments.vue`）：
  白底 + 发丝线，显示缩略图或类型图标、文件名、类型标签与体积；图片在历史回放时经
  axios 取 blob 再生成 object URL（鉴权是 `Authorization` 头，`<img src>` 拿不到凭据）。
  `chat_messages.attachments` 存 `[{id,name,mime,size,kind,downloadable}]`，
  `GET /messages` 会带回来 —— **刷新后卡片仍在**。旧消息只有 `attachment_name` 时
  退回单文件卡片。模型收到的是图片内容块或服务端抽取后的正文，不是“原文文件路径”。
- **上传必须让浏览器自己设 `Content-Type`。** `api/client.js` 的实例默认头是
  `application/json`，而 axios 不会替你改掉显式设置的头 —— `FormData` 会带着
  这个头发出去，服务端解析不到 `file`，回一个 **422 且 `detail` 是校验错误数组**。
  请求拦截器里对 `FormData` 请求 `delete headers['Content-Type']`，**新增任何上传
  接口都会踩到同一条**，所以修在拦截器里而不是每个调用点。
- **页头贴边、消息列居中。** 页头（收起按钮、标题、右侧动作）用普通
  `padding-inline`；跟 `--chat-column` 对齐会让收起按钮飘在离侧栏几百像素处，
  而它本该紧挨着它控制的那条侧栏。错误条同理。
- **页头只留**：收起/展开、当前会话标题、馆员与服务阶段、设置。
- 输入框是圆角大容器（`--radius-xl`）：上面是 textarea，下面一行左边三个胶囊、
  右边发送按钮。
- **消息、页头、输入区共用一条会话列宽**（`--chat-column`，定义在 `style.css`）：
  消息列用 `max-width + margin-inline: auto` 居中，另外两块用
  `padding-inline: max(基础值, calc((100% - var(--chat-column)) / 2))` 跟上。
  只给消息列限宽、另外两块铺满是常见的「差一口气」：气泡会靠左、右侧空一大块，
  而且上下对不齐。**改列宽只改这一个 token。**
- **对话区是白色工作区，助手是纯文本、用户消息是浅蓝气泡。** 靠「提问有气泡、回答是正文」
  区分两者，而不是给两边各套一个几乎同色的盒子。**页面底色不能和用户气泡同色**
  —— 撞色之后整页只剩一片没有层次的文字（这个 bug 真实发生过）。
  工具卡片、引用条、推荐反馈统一用 `--color-bg-subtle` 软底，不再用白底 + 硬边框。
- 会话标题由**后端模型生成**（首轮结束时经 `title` 帧下发），前端只负责写回列表项，
  不在本地截取首句。
- **「开启新对话」不立刻创建服务端会话**（`store.startNewChat()` 只清空当前会话）。
  立刻创建会在用户点一下就走开时留下空会话，而空会话永远等不到标题
  （标题来自首轮消息），侧栏里就多出一排「新对话」。真正的会话由 `sendMessage`
  在首次发送时创建。
- **服务阶段胶囊只显示短名**（`服务阶段 · 教师`），`身份（阶段特征）` 的完整写法与
  本阶段服务重点放在 tooltip 里。整串直接显示会让人看不懂它是什么
  （身份？筛选条件？服务模式？）。转换是纯函数：
  `utils/displayLabels.js` 的 `lifecycleStageShort()` / `lifecycleStageHint()`。

### 铺满整块（`meta.fullBleed`）

`AppLayout` 的 `.content` 默认 `padding: var(--space-6)` + `max-width: var(--content-max)`

- 居中。需要铺满的路由加 `meta.fullBleed: true`，它会换成 `.content--bleed`
  （去掉内边距与限宽，并把子元素拉满高度）。

**目前只有 `/chat` 用它。** 新增页面时先想清楚：正文类页面限宽才对，
只有「可用宽度本身就是功能」的页面（对话、画布、仪表盘）才该铺满。

## 长期记忆（`/memory`）

**独立页面，不在对话页里。** 两个原因：记忆面板宽 320px，一打开就盖住对话右侧；
而这里展示的是与当前这轮对话无关的长期数据，还要能改（重建 / 清空）。

- 展示四块：读者画像（院系 / 专业 / 年级）、偏好标签（带权重条与来源）、
  借阅分类、最近推荐。
- 阅读画像卡片里有**资料可见性**：`public`（登录读者可见）/ `peers`（仅撮合结果）/
  `private`（仅自己与管理员）；院系与专业默认隐藏，可单独开启。修改后立即清空社群快照。
- **「按借阅记录重新生成」只替换 `source == "borrowing"` 的标签。**
  `chat`（对话记忆工具）与 `feedback`（推荐反馈）是用户直接表达的信号，
  一次重算不该把它们抹掉 —— 否则用户点一下会连自己聊出来的偏好一起丢。
  同名标签已由其它来源存在时**跳过**，后端在响应里如实报出跳过数量。
- **「清空全部记忆」**走 `DELETE /memory/reset`，删除全部偏好标签与记忆条目；
  对话历史不受影响（那是另一张表）。前端二次确认后才调用。
- 数据边界：画像只能来自**该登录用户自己的行为**。开放数据里的读者标识是匿名占位值，
  与登录用户无法关联，所以页面里不出现「你常去的座位区」这类结论。

## 环境变量

| 变量                    | 默认值                  | 说明                                             |
| ----------------------- | ----------------------- | ------------------------------------------------ |
| `VITE_API_BASE_URL`     | `/api/v1`               | 前端 API 请求基础路径（`src/config.js` 读取）    |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000` | Vite 开发代理的后端目标（`vite.config.js` 读取） |

仓库中的 `.env.example` 与 `.env.development` 内容相同，都把 `VITE_API_PROXY_TARGET`
写成 `http://127.0.0.1:8000`；未设置时代码内回退值是 `http://localhost:8000`。

## 复用约定

前端曾有多份「各视图各写一遍」的实现，现已收敛。**新增代码请复用，不要再复制**：

| 需求               | 用这个                                                                   |
| ------------------ | ------------------------------------------------------------------------ |
| 展示错误信息       | `extractErrorMessage(err, fallback)`（`api/client.js`，会展开 422 数组） |
| 异步加载状态       | `useAsyncGuard(fallback)` → `{ loading, error, run }`                    |
| 后台长任务轮询     | `useBackgroundTask()` → `{ task, running, error, start, poll }`          |
| 日期 / 数字 / 条宽 | `utils/format.js`                                                        |
| 分类/来源/状态标签 | `utils/displayLabels.js`（唯一标签表）                                   |
| token / user 读写  | `utils/session.js`                                                       |
| 模态框外壳         | `components/common/BaseModal.vue`（Teleport + Esc + 统一 z-index）       |
| 全局轻提示         | `notify()`（`composables/useNotice.js`），由 `NoticeHost.vue` 单点渲染   |
| 加载骨架屏         | `components/common/AppSkeleton.vue`（`rows` / `variant` / `label`）      |
| 长任务状态         | `components/common/TaskStatus.vue`（只显示状态与耗时，不画百分比）       |
| 管理端数据表格     | `n-data-table`（Naive UI，远程分页须传 `remote` + `itemCount`）          |

三处有意保留的例外（不要当成漏改）：

- `AdminDashboard` / `KnowledgeManageView` 的页内横幅承载「成功 N 条 / 失败 M 条」这类批量汇总，信息量超过一条轻提示，且已有 `role` 与关闭按钮；再叠加 `notify()` 会双重播报。
- `BookSearchView` 的检索骨架是卡片网格，形状与 `AppSkeleton` 的列表/卡片形态不同，强行替换会改变加载态高度；保留形状，但与其它骨架共用 `--duration-*` 节奏。
- `@keyframes spin` 只在 `style.css` 定义一份。组件 scoped 块不再各写一份：Vue 只重写本块内定义过的 keyframes 名，全局名可直接引用；所有 spinner 时长统一到 `--duration-spin`。

样式同理：`.btn`、`.btn.ghost`、`.panel`、`.muted`、`.small` 只在 `style.css` 定义一次。
令牌按族分前缀：`--color-*`（亮暗两套）、`--space-*`、`--radius-*`、`--text-*`、`--leading-*`
（行距四档）、`--duration-*` / `--ease-*`（动效时长与缓动）、`--font-*`、`--transition-*`、`--shadow-*`。
尺寸、行距与动效不随主题，只在 `:root` 一份。
**未定义的 CSS 变量不会报错** —— 它会静默解析为空值；若写了硬编码兜底，
症状会变成暗色主题下那块面板恒为亮色。新增 `var(--x)` 前先对照 `style.css`，
并让 `npm run verify` 的 UI 契约与 `verify_contrast.mjs` 通过。

### 视觉语言

视觉规范全部在 `style.css` 的令牌层。
全局主题是白色工作区 + 浅灰侧栏 + 亮蓝主色；数字人文模块（特藏/展览/学人）使用独立的
`--dh-*` 暖纸子主题，不跟随全局 `--color-*`：

| 约定       | 令牌                                                      | 不要做                                              |
| ---------- | --------------------------------------------------------- | --------------------------------------------------- |
| 全局页面底 | `--color-bg`（白色 #ffffff）                              | 不要再用整页灰底去托白卡片                          |
| 全局侧栏   | `--color-sidebar-bg`（#f9fafb）+ `--color-sidebar-border` | 不要把顶栏也刷成浅灰，横向条会切断侧栏              |
| 全局卡片   | `--color-surface` + 1px `--color-border`                  | 不要加投影（`--shadow-md` 已是 `none`）             |
| 软底块     | `--color-bg-subtle`（表头 / 工具块 / 选中项）             | 不要用 `--color-surface` 或 `--color-bg` 代替       |
| 深内嵌块   | `--color-inset`（拖放区 / 代码片 / 配置区）               | 不要在白色工作区与白卡上同用一档看不出层次的底色    |
| DH 页面底  | `--dh-paper`（暖纸）/ `--dh-ink`（暖墨）                  | 不要在 DH 页直接写 `--color-bg` / `--color-surface` |
| 主行动点   | `--color-primary-strong` 填充 + `--color-on-primary` 字   | 不要给导航激活态、页签、选中项涂亮蓝                |
| 正文强调   | `--color-primary-text`（深一档，够 4.5:1）                | 不要用主蓝直接写小字                                |
| 标题层级   | `--text-display-md` / `-sm` + `--weight-regular`          | 不要给 display 加粗到 600 以上                      |
| 行距       | `--leading-tight` / `-normal` / `-body` / `-loose`        | 不要在组件里另写 `line-height: 1.6`                 |
| 动效节奏   | `--duration-fast/normal/slow/spin` + `--ease-*`           | 不要各页自定 spinner 转速或重复 reduced-motion 块   |
| 代码与数字 | `--font-mono`、`font-variant-numeric: tabular-nums`       | 不要写 `'JetBrains Mono', Consolas…` 字面值         |
| 图表       | `utils/chartTheme.js` 的 `CHART_COLORS`                   | 不要在图表里另写蓝紫 slate 色板                     |

字体由 `@fontsource-variable/inter` 与 `@fontsource-variable/jetbrains-mono`
在 `main.js` 引入、构建时打进 `dist`（离线部署下 CDN 会静默失败）。
`--font-serif` 只给特藏/展览/学人三个页面的文献标题用。
语义色小字（success / warning 等）贴着 4.5:1 阈值，没有余量；
`scripts/verify_contrast.mjs` 会在 `npm run verify` 里核算亮暗两套与 DH 组合，
禁用态与纯装饰按 WCAG 豁免但会记录基线，防止后续调色继续变淡。

### 主题切换

侧栏底部的三档菜单（跟随系统 / 浅色 / 深色）由 `components/common/ThemeToggle.vue`
渲染，状态在 `composables/useThemeMode.js`。

- **生效值写在 `<html data-theme="light|dark">`**，`style.css` 用
  `:root[data-theme='dark']` 覆盖令牌，不再用 `@media (prefers-color-scheme)` ——
  媒体查询做不到"用户选了浅色但系统是深色"。
- `system` 这一档由 `useThemeMode` 解析成具体值再写属性；系统主题变化时重新解析，
  但只在 `system` 模式下应用，明确选择不会被系统覆盖。
- 少数 `--color-*` 令牌在亮暗两套里**刻意保持同值**（主色实心填充、危险色实心填充与
  `--color-on-*`）。`verify_contrast.mjs` 会把同值清单打印出来供核对，不判失败；
  DH 的 `--dh-*` 语义色明暗同值同样是有意保留独立展厅氛围，改动前先做双主题视觉走查。
- 选择存在 `localStorage['ai-library-theme']`，跨标签页通过 `storage` 事件同步。
- `index.html` 里有一段内联脚本在首帧前先写一次属性，否则会先闪一帧亮色。
  **改存储键或默认逻辑时两处必须一起改。**
- 主题变化时 `apply()` 会派发 `window` 上的 `themechange` 事件：ECharts 与 G6
  读不了 CSS 变量，靠它重新取色（`SpaceChart`、`InterestGraphPanel`、`GraphCanvas`）。

## Naive UI 适配

管理端面板按需使用 [Naive UI](https://www.naiveui.com)（当前：管理仪表盘的
`NDataTable`）。索引管理的状态图表复用 `components/space/SpaceChart.vue` 的通用
ECharts 容器（图表模块仍在组件挂载时才动态导入，不让管理首屏加载整套 ECharts）。适配原则：

- **主题单一事实源是 `style.css`**：`composables/useNaiveTheme.js` 在运行时把
  `--color-*` 令牌读成 `themeOverrides` 交给 `App.vue` 里的 `NConfigProvider`。
  给 Naive 组件调样式优先加令牌映射，不要写死的十六进制色。
- **按需引入**：从 `'naive-ui'` 具名导入用到的组件即可（tree-shaking 生效）；
  重组件（如 `NDataTable`）只会进入引用它的懒加载路由 chunk。
- **远程分页**：服务端分页的表格必须同时给 `remote` 与 pagination 里的
  `itemCount`，缺 `remote` 时 Naive 按 `data.length` 算页数，翻页会失效。
- 中文文案由 `App.vue` 的 `:locale="zhCN"` 提供，新增组件无需自行翻译。

## 馆藏布局（三维示意平面）

`views/LibraryLayoutView.vue` + `components/layout-map/`，路由 `/layout`，公开访问。

- **数据是 2025-09-01 原图手动描点后直角化的 v5.1 模型，不是当前书架坐标。**  
  每层有独立 `relativePlanAspect`、`footprintUV`、`openAreas`、`zones` 与 `features`；  
  界面只显示楼层、分区、架号与定位状态，不再堆叠模型免责声明或操作说明。  
  具体架位以馆藏目录与现场架标为准。
- **所有轮廓与图元是 1px 正交网格上的直角边。** 近似矩形取包围盒，L 形/凹口保留；  
  中庭统一为 72×106 的居中矩形。开敞区是叠加边界，不挖楼板孔洞。
- **当前只含 v5 主色块与中庭，不含卫生间、楼梯、房间号等设施点。** 不要再用旧数据  
  补设施标记；设施需要后续单独描点。
- 三维用 three.js（正交相机 + 轴测），路由级懒加载；`floorGeometry.js` 负责  
  UV → 平面画布换算（高度按层比例），`LayoutScene.vue` 只负责场景、拾取与标签。  
  一个分区可以有多个离散书架段，定位时逐个画金色圆环，不生成平均中心。
- **图书详情页（独立页与检索详情抽屉）的每个馆藏复本都有“定位”入口。** 入口把该复本的 `call_no`、馆藏地原文和  
  `shelf_number` 带到 `/layout`；布局页会在同一分区的多个书架段中按 `shelfStart` /  
  `shelfEnd` 匹配具体色块。例如 F 类分为 43–45、46–60、61–70 三段时，48 架只定位  
  到 46–60 段，而不是整个 F 区。
- 定位优先使用书目详情带过来的 `?shelf=` 馆藏地原文；没有馆藏地时才按索书号分类号  
  推断楼层/学科区，并在结果卡和场景标签中标记「分类推断（示意）」。密集书库导向服务台，  
  不导航闭架区。只到楼层时用整层轮廓描边，不在地板中央伪造一个架位点。
- **空分组保留在数据里但不渲染、不进入图例。** 当前 F4 的 P/Q/R/S、T–TM、TN、TU、  
  U/V/X/Z、新书区尚未描色，分类兜底只能到楼层。
- 标签是 HTML 覆盖层（每帧投影定位），不是贴图；切楼层时隐藏层标签必须在  
  `updateView` 末尾立即收起，不能只等 rAF。分区标签会做屏幕空间碰撞检测，  
  定位激活时只保留金色定位标签。
- 搜索框与定位按钮是两个完整胶囊；索书号与馆藏地是两个独立字段，窄屏下输入框  
  `flex-basis` 为 0，按钮不会被挤出视口。
- 高亮只强调命中的书架段；定位环只表示直角化色块锚点，不表示具体书架格位。

## 注意事项

- SSE 使用原生 `fetch` + `ReadableStream`，而非标准 `EventSource`（需要 POST + JSON body）。
- 书目卡片读取后端的 `cards` 字段，按 `mode` 显示“候选书目 / 检索结果 / 馆藏位置”；
  推荐与检索使用横向书架、一屏 2 本，支持左右拖动/滑动，标题右侧箭头也可点击翻页，反馈固定在卡片底部操作行
  （桌面与触屏一致），检索结果与馆藏位置不显示反馈。在线卡片对可见条目按需查询馆藏，
  显示馆藏 N / 无馆藏 / 馆藏未知。后端已按正文引用顺序前置推荐候选。
  标题/元信息区可点击进入 `/books/detail/:id`，反馈按钮不会触发跳转；详情页返回
  回到原对话。没有 `cards` 的旧消息才退回“正文书名解析 + 底部反馈块”的兼容路径。
- 上下文开关默认开启（`keepContext = true`），对应后端 `MessageRequest.keep_context` 的默认值。
- 游客模式自动生成 `guest-<randomHex>` 会话 ID，不持久化到服务端。
- 生产部署需为静态站点配置 history 回退（`try_files $uri $uri/ /index.html;`），
  可直接参考 `nginx.example.conf`。

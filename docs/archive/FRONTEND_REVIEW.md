# 前端专项审查报告

> **历史快照**：本文件记录的是 2026-10-24 当日的审查与修复结果，**已不代表当前代码状态**。
> 当前验收请以最新代码与 `frontend/README.md` 为准。以下出现的“已修复”只表示当时核对通过。

- 审查日期：2026-10-24
- **当时的修复记录（2026-10-24，两轮）**：当时报告列出的 P1/P2/P3 已处理并通过当天的全量守卫（前端 build / format / verify，后端 ruff / check_docs / pytest 904 通过）与浏览器冒烟。第二轮补齐的三项遗留：
  - F-P3-6（活动列表瘦身）：后端新增 `ActivitySummaryOut`（列表不带 `content`），前端 `openDetail` 改为异步拉取完整条目并区分「载入中 / 无正文」；实测列表响应已无 `content`、详情弹窗正常渲染正文；
  - F-P2-18（色板合并）：三族等值色板（`--dh-*` / `--sch-*` / `--exh-*`）合并为 style.css 里的单一 `--dh-*` 正典（亮暗两套），特藏 / 学人 / 展览三页共 89 处引用统一替换，零视觉变化（三页实测背景/文字色与合并前一致）；
  - F-P3-12（层级与断点）：新增 `--z-menu/--z-backdrop/--z-drawer/--z-floating/--z-sidebar-overlay/--z-sidebar/--z-modal` 七级层级 token 并替换全部全局 z-index；11 处散置断点吸附到 560/640/767/900/1023 标准档（幅度 ≤47px），刻度说明写在 `style.css` 顶部。
  - 后端已重启（原进程未开 `--reload`），知识库 `status` 字段与活动列表瘦身均已在线上生效。
- 审查对象：`frontend/`（Vue 3 + Vite + Pinia + Vue Router；16 个页面视图，约 2.2 万行）
- 审查方法：
  1. **静态审查**：7 个分区子代理按领域分片通读全部源码（对话与 SSE、检索与知识库、特藏与图谱、活动与消息、管理端与数据页、基础设施与样式系统、横切扫描）；
  2. **浏览器实测**：游客与管理员双视角走查，桌面 1440×900 与移动 390×844 双断点，共采集 19 张截图；
  3. **视觉评审**：对 6 个关键页面（智能问答、馆藏检索首页/结果页、特藏展厅、空间使用分析、管理仪表盘）的截图做审美与层级评审，结论已对照源码核实。
- 声明：本次审查**未修改任何源代码与业务数据**；演示账号 admin/123456 仅用于本地登录走查。
- 去重基线：与 `CODE_REVIEW.md`（2026-10-21）已登记问题去重；其中部分条目经实测已修复，见 §2。

---

## 1. 总体评价

| 维度 | 评价 | 代表问题 |
| --- | --- | --- |
| 架构与基础设施 | `api/client.js`、`utils/session.js`、`useAsyncGuard`、`utils/format.js` 四件套质量高；SSE 解析纯函数化并有 `verify_sse.mjs` 守卫；URL 驱动的两级检索是教科书式实现 | `useAsyncGuard` 采用率仅 5/15 视图；`AdminDashboard` 绕过 api 层直连 axios |
| 视觉设计 | 设计 token 体系完整（注释即决策记录，含实测对比度）；特藏展厅的暖纸数字人文气质成立；对话页三栏骨架比例合理 | 暗色主题缺 `color-scheme`；`SpaceView` 是全站唯一无响应式适配的页面；图表不跟随主题切换 |
| 交互逻辑 | 弹窗栈、焦点管理、遮罩不关闭等细节有明确设计；AI 过程时间线体验好 | **3 个 P1**：输入法回车误发送、管理端弹窗错误被遮罩挡住、活动编辑器 Esc 防丢保护失效 |
| 状态反馈 | 流式状态（`streamStates` 按会话隔离 + sentinel finally）很扎实 | 非 stream 路径的失败反馈系统性偏弱：错误写在被遮罩挡住的位置、静默失败、死状态 |
| 一致性 | 公共类（`.list-toolbar`/`.segmented`/`.notice-banner`）在活动/消息两页收敛 | 状态标签、图标语义、分页组件、确认对话框存在多套并行实现 |
| 可维护性 | 无未定义 CSS 变量、无 CSS 级颜色兜底（整类静默故障已消灭）、无 `alert()` | `SpecialCollectionView` 2771 行（约 130 行死样式）；dh 色板三份平行定义 |

总体结论：**前端基础盘扎实、审美方向正确，问题集中在「失败路径的用户反馈」与「一致性漂移」两类**。没有发现架构级错误；3 个 P1 都是局部修复（合计改动预计 < 100 行）。

---

## 2. 对照 CODE_REVIEW.md：已验证修复的条目

以下 `CODE_REVIEW.md` 已登记的前端问题，本次实测确认**已经修复**，后续无需再跟进：

| 原编号 | 问题 | 现状 |
| --- | --- | --- |
| P2-11（部分） | 规章列表固定 20 条、无总数 | 已有总数与跳页输入 |
| P2-11（部分） | 管理端图书无分页 | 已有分页 |
| P2-12（部分） | `WechatImportDialog` 无焦点陷阱 | 已迁移 `ModalShell`，焦点管理完整 |
| P2-12（部分） | 暗色 `pre` 硬编码浅底 | 已改用 token |
| P2-13（部分） | `highlight.js` 全量引入 | 已按需注册 + `html:false` + 40ms 节流 |
| P2-18 | 角色下拉缺 teacher、重置密码明文 | 均已修复 |

仍未修复的已知项（P2-11 活动固定 50 条、P2-13 特藏 chunk、P3-7 巨型 SFC、P3-8 `aria-live`/`reduced-motion` 等）不再重复展开，仅在本报告中补充新证据时引用原编号。

---

## 3. P1 问题（3 项）

### F-P1-1 中文输入法候选确认回车会直接发送消息

- **位置**：`frontend/src/components/chat/ChatInput.vue:80-85`
- **事实**：Enter 发送分支没有输入法组合保护。中文输入法选字时按 Enter（确认候选）会走发送逻辑，且发送的是组合完成前的旧值。
- **影响**：所有中文用户在对话页的高频误操作——想上屏候选词却把半截拼音/旧内容发了出去，且不可中断（SSE 已发出、计费已发生）。本项目主要用户就是中文读者，这是全站最高频路径上的缺陷。
- **建议**：

  ```js
  function onKeydown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault()
      send()
    }
  }
  ```

  一行守卫，`keyCode === 229` 覆盖 Safari 等不设 `isComposing` 的场景。

### F-P1-2 管理端弹窗保存失败时错误被遮罩挡住，且可重复提交

- **位置**：`frontend/src/views/AdminDashboard.vue:105-121、216-236、244-254、315`（错误写入页面级横幅）；`:579、637-643、667`（提交按钮无进行中禁用）
- **事实**：图书编辑、用户编辑、重置密码三个弹窗的保存失败都把错误写进页面顶部的 error 横幅，而横幅的 z-index 低于 Teleport 弹窗遮罩（z-1000），用户在弹窗里看不到任何反馈；同时提交按钮没有 saving 状态。
- **影响**：双重后果——失败静默（管理员以为保存成功就关掉弹窗）；双击重复创建（用户/图书出现重复行）。
- **建议**：错误显示在弹窗内部 + 提交中禁用按钮。同仓库已有成熟模式可直接套用：`AdminFormModal` 与 `KnowledgeManageView` 的 `formError`/`formSaving`。

### F-P1-3 活动编辑器「未保存时忽略 Esc」保护完全失效

- **位置**：`frontend/src/views/ActivityCenterView.vue:386-398、639-644`；根因在 `frontend/src/components/common/BaseModal.vue:103-108`
- **事实**：`BaseModal` 在 document **捕获阶段**监听 Esc 并 `stopPropagation()`，因此视图层在冒泡阶段注册的 `onDocumentKeydown`（含「有未保存修改时忽略 Esc」的守卫）永远不会执行；而 `@close` 绑定的关闭是无条件的。
- **影响**：管理员在活动编辑器里填了一整份表单后误按一次 Esc，全部丢失——这正是当初专门写守卫要防的场景，守卫本身是死代码。
- **建议**：把脏检查移进关闭链路：视图的 `@close` 处理器里先比对 `editorSnapshot`，有修改时弹确认；或给 `ModalShell`/`BaseModal` 增加 `before-close` 守卫属性（顺带惠及其它需要防丢的弹窗）。同时删除已经无效的 `onDocumentKeydown` 死代码。

---

## 4. P2 问题

### 4.1 失败路径的用户反馈（共性主题）

本组问题是同一个模式在不同页面的实例：**成功路径体验完整，失败路径要么看不见、要么无反馈、要么状态卡死**。

| 编号 | 位置 | 事实 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| F-P2-1 | `stores/chat.js:428-429`（对照 `:309`） | 零产出分支（模型无输出即断开）清了 `error` 但不设 `errorSessionId` | 用户看到消息发出后无声无息，无任何错误提示 | 零产出分支同样标记会话错误态 |
| F-P2-2 | `views/RegulationView.vue:161-173` | 删除失败时错误横幅在弹窗遮罩之下（同 F-P1-2 模式）；「重试」按钮调的是 `doSearch` 而不是重试删除 | 删除失败被静默掩盖；重试按钮文不对题 | 错误进弹窗；重试语义对齐 |
| F-P2-3 | `views/KnowledgeManageView.vue`（批量删除） | 批量删除弹窗失败/成功后不关闭、可反复点击；`batchDeleting` 是死状态；一次发起约 100 个并发 DELETE 且无进度 | 重复删除请求；长时间无任何进度反馈 | 复用单删除的确认-反馈模式；批量走进度态 |
| F-P2-4 | `views/CommunityView.vue`（重算按钮） | 兴趣图谱重算是全量嵌入重算，按钮无进行中禁用、无二次确认 | 可连点触发多次昂贵重算 | 加禁用 + 确认文案说明耗时 |
| F-P2-5 | `views/SpecialCollectionView.vue`（图谱 tab） | 切换筛选/聚焦重新查询时旧画布原地滞留，无 loading 反馈 | 用户不知道点了有没有生效 | 查询期间显示加载态（覆盖层即可） |
| F-P2-6 | `views/SpaceView.vue`（首屏） | 无首屏加载态；空态文案把「加载中」也报成「暂无数据」 | 首次进入误以为没有数据 | 加 loading 骨架并区分三态 |
| F-P2-7 | `views/ChatView.vue:186、208、223` | 会话列表加载/删除/重命名失败只进 `console.error` | 侧栏操作失败无感知 | 统一走页面级提示 |

### 4.2 数据时效与状态一致性

| 编号 | 位置 | 事实 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| F-P2-8 | `components/chat/PersonaLifecycleBar.vue:81-101` | 生命周期阶段只在组件挂载时取一次；登录身份变化（尤其登出/换号）不刷新 | 换号后残留上一账号的阶段胶囊，属于隐私观感问题 | watch 身份变化重取；人格菜单补外点关闭 |
| F-P2-9 | `views/BorrowingView.vue:54-62` | 状态筛选的 `overdue` 分支永不出现：后端没有翻转逻辑，前端也没有本地计算 | 「逾期」筛选是死选项 | 前端按 `borrowed && due_date < now` 计算，或后端补状态 |
| F-P2-10 | `views/KnowledgeManageView.vue` | 「content 为空且标记处理中」的条目在处理失败后永远显示处理中 | 状态卡死无解 | 处理失败要落终态并可手动重试 |
| F-P2-11 | `views/SpaceView.vue`、`components/`（ECharts 图表） | 图表主题在初始化时读一次 `prefers-color-scheme`，无 `matchMedia` 变化监听 | 系统切换深浅色后图表配色不跟随，与页面脱节 | 监听变化并 `setOption` 更新 |

### 4.3 动线断头路与可达性

| 编号 | 位置 | 事实 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| F-P2-12 | `views/BookSearchView.vue`；`stores/books.js:56-62`、`api/books.js:19` | 检索动线止步于结果卡片：没有详情页/抽屉；`getLocation`/`location` 相关代码是死代码 | 用户看不到馆藏详情与架位，工具侧的 `get_book_detail` 能力在页面上够不着 | 补详情抽屉（复用特藏 `ItemDetailDrawer` 模式）；或删掉死代码收敛 API 面 |
| F-P2-13 | `views/SpecialCollectionView.vue`（manage tab） | 管理列表 10,417 条只提供上一页/下一页，无跳页、无每页大小 | 中间位置的条目实际不可达（P2-11 同款问题的特藏实例） | 换用带跳页的共享分页组件 |
| F-P2-14 | `views/LatestNewsView.vue`、`views/ActivityCenterView.vue` | 自建分页/无分页与 `PagerBar` 并存 | 分页交互三套形态 | 统一收敛到共享组件 |

### 4.4 暗色与响应式

| 编号 | 位置 | 事实 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| F-P2-15 | `src/style.css:112` | 未声明 `color-scheme: light dark` | 暗色下原生控件（滚动条、输入框、select）仍是亮色，特藏暖纸页右侧的深色原生滚动条尤其突兀 | `:root` 上补声明 |
| F-P2-16 | `views/SpaceView.vue` | 全站唯一没有任何 `@media` 的页面；19 处硬编码字号（含 10px/11px） | 窄屏不可用；小字可读性差 | 补断点；字号走 token |
| F-P2-17 | `views/LatestNewsView.vue:483-486` | 「讲座」徽章硬编码浅紫，无暗色覆盖 | 暗色下突兀（横切扫描仅有的 3 处真·硬编码色之一） | 换 token |

### 4.5 结构性维护债

| 编号 | 位置 | 事实 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| F-P2-18 | `views/SpecialCollectionView.vue:1400-2602` | 约 130 行死样式（迁 G6 后遗留）；dh 色板三份平行（`--dh-*`/`--sch-*`/`--exh-*`）+ base/skin 双层 | P3-7 的深化：样式漂移温床 | 删死样式；三份色板合并为一个参数化主题 |
| F-P2-19 | `views/AdminDashboard.vue` | 直连 axios，没有 `api/admin.js` | 与「页面不直接碰 HTTP」的既有分层约定不符 | 抽 api 模块 |
| F-P2-20 | `views/SpecialCollectionView.vue:319、546、579`；`views/ActivityCenterView.vue:311` | `window.confirm` 与 `ConfirmDialog` 并存 | 确认体验两套、`window.confirm` 不可样式化 | 统一 `ConfirmDialog` |
| F-P2-21 | `src/style.css:481` | `.stat-strip` 用 `minmax(0, 1fr)`，永不换行 | 窄屏统计条溢出 | 窄屏改 `auto-fit` 或纵向堆叠 |
| F-P2-22 | `stores/chat.js` | `messages`/`streamStates` 按会话累积、永不驱逐 | 长使用会话的内存缓慢增长 | 会话切换或数量阈值时清理 |

---

## 5. P3 问题（精选）

| 编号 | 位置 | 事实 | 建议 |
| --- | --- | --- | --- |
| F-P3-1 | `components/layout/SideBar.vue` | `collapsed` prop 语义反转（true 表示展开） | 改名 `expanded` 或反转语义 |
| F-P3-2 | `components/common/AppIcon.vue` | 名称↔图形双份手工清单，无一致性守卫 | 表驱动 + 单一清单 |
| F-P3-3 | `src/style.css` | 死 token：`--color-primary-hover`、`--text-2xl` | 删除 |
| F-P3-4 | `views/LatestNewsView.vue:269、279、353` | 绕过 `safeExternalUrl` 直接开链接 | 统一走工具函数 |
| F-P3-5 | 多视图 | 状态标签（活动/消息/借阅）散落各视图，违反 `displayLabels` 单一来源 | 收敛到 `displayLabels` |
| F-P3-6 | 后端配合 | 活动列表每页携带全文 `content`（应为 SummaryOut） | 列表瘦身 |
| F-P3-7 | `components/knowledge/PdfUploadDialog.vue` | `display:none` 的输入键盘不可达；移除文件后 input value 不清空；无客户端 50MB 预校验 | 可见性改 `visually-hidden` 方案；补校验 |
| F-P3-8 | `components/knowledge/WechatImportDialog.vue` | 跨打开不重置状态 | 打开时重置 |
| F-P3-9 | `api/client.js:67` | `console.error` 无环境门控 | 生产静默或接日志通道 |
| F-P3-10 | `router/index.js:159-161` | `requiresAdmin` 失败静默弹回 `/chat`，无提示 | 闪一条「需要管理员权限」提示 |
| F-P3-11 | `index.html` | 缺 `description`/`theme-color`；`html { font-size: 16px }` 钉死 | 补 meta；字号交给浏览器设置 |
| F-P3-12 | 各视图 | z-index 未 token 化；断点存在 9 个 ad-hoc 值 | 收敛为 token/常量 |
| F-P3-13 | `frontend/README.md` | 路由数写 18、实际 19；侧栏名称有过期写法 | 跑 `check_docs.py --fix` 口径同步 |
| F-P3-14 | `views/SpecialCollectionView.vue` | `--dh-radius` 定义在页面而非 `style.css`，`GraphCanvas` 跨组件依赖页面级变量 | 上移到 `style.css` |
| F-P3-15 | `utils/toolMeta.js`（图标语义） | 「官网同步」用 `upload-cloud` 图标，语义应为外部链接 | 换 `external-link` |
| F-P3-16 | 对话页（产品决策） | `/special` 等 standalone 页无登录入口，游客看完特藏找不到登录路 | 需产品决策后补入口 |

---

## 6. 视觉走查观察（6 页截图评审）

> 以下为视觉模型评审 + 源码核实后的结论。「虚影」类初判已剔除（核实为 `dh-rise`/`dh-fade` 入场动画的截图时机问题，非缺陷）。

1. **智能问答（游客）**：三栏骨架（导航 240px / 会话历史 240px / 对话区）比例合理，分组标签信息架构清晰，空态文案得体。核心页面观感达标。
2. **馆藏检索首页**：经典居中搜索门户，层级清晰、按钮作为唯一强调色焦点明确；不足是**视觉重心整体偏左**，以及细节处有「低成本感」（对齐与间距的打磨）。
3. **馆藏检索结果页**：走查截到的加载态是**一行纯灰字「搜索中...」，无骨架屏**——全站加载态设计不统一（特藏已有 shimmer 骨架，检索页没有），建议统一为骨架方案。
4. **特藏展厅**：暖纸底 + 深棕 hero 的「古籍档案馆」隐喻成立，衬线标题与气质匹配，低饱和标签克制不抢戏，是全站审美完成度最高的页面。问题：hero 区信息密度过低（约占首屏 1/3 却内容稀疏）；muted 正文用了 `opacity: 0.72`（`SpecialCollectionView.vue:1545`），在暖纸底上对比度偏低；原生深色滚动条贴边突兀（见 F-P2-15）。
5. **空间使用分析**：蓝白后台风格规范、AI 洞察思路好；但偏「数据倾倒」——6 个统计指标并列无主次，洞察区以长段落为主，可读性弱于其它页面。
6. **管理仪表盘**：干净轻量、卡片层级清晰；问题是「卡片孤岛」——只有概览数字，缺趋势图与快捷操作，作为仪表盘的决策支撑不足。

---

## 7. 值得保留的设计（审查中确认的亮点）

- **弹窗体系**：`BaseModal` 的 `openModals` 栈 + `lockDepth` + 焦点归还；「遮罩不关闭、Esc/关闭按钮关闭」的产品决策及回归注释。
- **SSE 实现**：行缓冲手写解析抽成纯函数并有 `verify_sse.mjs` 守卫；`streamStates` 按会话隔离 + sentinel finally。
- **URL 驱动的两级检索**：`utils/bookSearchQuery.js` 纯函数决定「进页面要不要查数据」，刷新/分享/前进后退全部正确。
- **`useAsyncGuard`**：`latest`/`latestKey` 设计正确（loading 复位只取决于 pending）——问题只是采用率，不是实现。
- **零图片 CSS 纹样封面**、**token 注释即决策记录（含实测对比度）**：设计系统的文档化程度高于绝大多数同规模项目。
- **`MemoryView` 确认文案与后端删除范围逐字一致**（「只删推荐记录、不动偏好标签」），罕见的诚实确认框。
- **图谱交互**：`focusActionForNode()` 点击必回后端重查（不本地 1 跳）+ `verify_graph_model.mjs`/`verify_graph_styles.mjs`/`verify_graph_render.mjs` 三件套守卫。
- **AI 过程时间线**：只渲染服务端 `tool_steps.summary`、思考与回答双通道、自动跟随不抢滚动。
- **`InterestGraphPanel`**：ECharts 按需动态导入 + 暗色适配 + `escapeHtml`。

---

## 8. 行动建议（按优先级）

1. **立即修**（合计 < 100 行）：F-P1-1（一行 IME 守卫）、F-P1-2（套用现成 `formError`/`formSaving` 模式）、F-P1-3（脏检查移入 close 链路）。
2. **本周内**：4.1 组失败反馈七项（同模式批量修）；F-P2-8（换号残留，隐私观感）；F-P2-15（一行 `color-scheme`）。
3. **迭代内**：F-P2-12 检索详情动线（先决定产品形态）；F-P2-16 空间页响应式；F-P2-18/19 特藏死样式与管理端 api 层。
4. **择机清理**：P3 清单 + `useAsyncGuard` 推广到其余 10 个视图。
5. **产品决策后动手**：F-P3-16（standalone 页登录入口）。

---

## 9. 审查边界：这些不是缺陷

以下表现经与 `AGENTS.md` 核对为**刻意设计**，审查中未计为问题，修改时也不要「顺手优化」掉：

- 对话页 `fullBleed` 铺满与白底、用户气泡浅色；
- 弹窗点遮罩不关闭；
- 侧栏管理项置底、空段不渲染；
- 会话侧栏常驻（非抽屉）、「新对话」不预创建服务端会话；
- 思考过程默认收起、绝不渲染工具原始返回；
- 页头贴边不跟 `--chat-column` 对齐；
- `/special` 全屏独立展厅不套应用侧栏；
- 管理端各页对管理员可见的 AI 面板。

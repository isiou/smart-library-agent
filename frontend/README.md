# Frontend — AI 图书馆智能系统

基于 Vue 3 + Vite + Pinia 的智能图书馆前端。

## 技术栈

| 层   | 技术                                      |
| ---- | ----------------------------------------- |
| 框架 | Vue 3 (Composition API, `<script setup>`) |
| 构建 | Vite 8                                    |
| 状态 | Pinia 3                                   |
| 路由 | Vue Router 4                              |
| HTTP | Axios + Fetch (SSE)                       |
| 样式 | CSS 自定义属性 + scoped styles            |

## 快速启动

```bash
cd frontend
npm install
npm run dev           # http://localhost:5173
npm run build         # 生产构建
npm run format        # Prettier 格式化
```

## 项目结构

```
frontend/
├── package.json
├── vite.config.js
├── index.html                    # 入口 HTML (zh-CN)
└── src/
    ├── main.js                   # Vue 初始化
    ├── App.vue                   # 根组件 → AppLayout
    ├── style.css                 # 全局设计系统 (CSS 变量 + 工具类)
    ├── router/
    │   └── index.js              # 8 条路由 + beforeEach 守卫
    ├── stores/
    │   ├── auth.js               # 认证 (token/user/login/logout)
    │   ├── chat.js               # 聊天 (sessions/messages/SSE 流状态)
    │   ├── books.js              # 图书搜索
    │   ├── borrowing.js          # 借阅记录
    │   └── knowledge.js          # 知识库 CRUD
    ├── api/
    │   ├── client.js             # Axios 实例 (拦截器/401 处理/自动重试)
    │   ├── auth.js               # POST /auth/login
    │   ├── books.js              # GET /books/*
    │   ├── borrowing.js          # GET /borrowing/my
    │   ├── chat.js               # 会话 CRUD + SSE 流式 sendMessage
    │   ├── knowledge.js          # 知识库 CRUD + 上传/导入/索引
    │   ├── memory.js             # 记忆/画像/反馈/重置
    │   └── regulations.js        # 规章 CRUD + 重建索引
    ├── views/
    │   ├── LoginView.vue         # /login (guest only，组件内嵌调用)
    │   ├── ChatView.vue          # /chat (核心：对话 + 登录 + 记忆面板)
    │   ├── BookSearchView.vue    # /books
    │   ├── BorrowingView.vue     # /borrowing
    │   ├── KnowledgeManageView.vue  # /knowledge (admin only)
    │   ├── RegulationView.vue    # /regulations
    │   └── AdminDashboard.vue    # /admin (admin only)
    └── components/
        ├── layout/
        │   ├── AppLayout.vue     # 全局布局 (SideBar + NavBar + router-view)
        │   ├── NavBar.vue        # 顶部导航 (标题/用户/退出)
        │   └── SideBar.vue       # 左侧菜单 (5 项，admin 过滤)
        ├── common/
        │   ├── AppIcon.vue           # 内联 SVG 图标 (20+ 图标)
        │   ├── ConfirmDialog.vue     # 通用确认模态框
        │   ├── AdminFormModal.vue    # 管理员 CRUD 模态表单
        │   └── LoginModal.vue        # 登录弹窗
        ├── chat/
        │   ├── MessageList.vue       # 消息容器 (欢迎屏/加载/自动滚动)
        │   ├── ChatBubble.vue        # 单条消息 (工具调用/源引用/推荐反馈)
        │   ├── ChatInput.vue         # 输入框 (Enter 发送)
        │   ├── MarkdownContent.vue   # Markdown 渲染 (markdown-it + highlight.js)
        │   ├── StreamingText.vue     # 流式文本 + 光标
        │   ├── ToolCallCard.vue      # 工具调用卡片 (可折叠)
        │   ├── StepIndicator.vue     # 处理步骤胶囊
        │   └── MemoryPanel.vue       # 长期记忆侧边面板
        └── knowledge/
            ├── PdfUploadDialog.vue   # PDF 上传 (含 DeepSeek 精炼选项)
            └── WechatImportDialog.vue  # 微信文章导入
```

## 路由 & 权限

| 路径               | 页面                | 认证 | 管理员 | 说明                         |
| ------------------ | ------------------- | ---- | ------ | ---------------------------- |
| `/login`           | LoginView           | 访客 | —      | 已登录用户自动跳转 /chat     |
| `/chat`            | ChatView            | 可选 | —      | 核心对话页                   |
| `/books`           | BookSearchView      | 可选 | —      | 图书搜索                     |
| `/borrowing`       | BorrowingView       | 是   | —      | 个人借阅记录                 |
| `/regulations`     | RegulationView      | 可选 | —      | 规章查看；管理员额外有增删改 |
| `/knowledge`       | KnowledgeManageView | 是   | 是     | 知识库                       |
| `/admin`           | AdminDashboard      | 是   | 是     | 系统统计                     |
| `/:pathMatch(.*)*` | —                   | —    | —      | 404 → /chat                  |

### 侧边栏可见性

| 角色    | 可见菜单项                                                          |
| ------- | ------------------------------------------------------------------- |
| student | 智能对话、图书检索、借阅记录、规章查询 (4 项)                       |
| admin   | 智能对话、知识库、图书检索、规章查询、管理仪表盘 (5 项)             |

## 认证流程

1. 登录 → `POST /auth/login` (FormData) → 获取 JWT + user info
2. 存储到 `localStorage` (`auth_token`, `auth_user`)
3. Axios 请求拦截器自动注入 `Authorization: Bearer <token>`
4. SSE fetch 手动从 localStorage 读取 token
5. 401 响应 → 清除存储 → 重定向 `/login`
6. 路由守卫检查 token 和 role

## SSE 流式协议

聊天消息通过 `POST /api/v1/chat/messages` 发送，使用 `fetch` + `ReadableStream` 解析 SSE 事件：

| 事件类型      | 数据                     | 触发           |
| ------------- | ------------------------ | -------------- |
| `metadata`    | `{ session_id }`         | 流开始         |
| `token`       | `{ text }`               | LLM 输出 token |
| `tool_call`   | `{ tool, args, status }` | 工具调用开始   |
| `tool_result` | `{ tool, content }`      | 工具调用结束   |
| `error`       | `{ detail }`             | 错误           |
| `done`        | `{ full_response }`      | 流完成         |

## 设计系统

完整的 CSS 自定义属性系统（浅色/深色主题），包含：

- 调色板 (primary/secondary/text/surface/border/error/warning/success)
- 间距刻度 (space-1 ~ space-12)
- 排版 (text-xs ~ text-3xl)
- 圆角/阴影/过渡
- 工具类：`.btn-*`, `.badge-*`, `.modal-*`, `.form-*`, `.status-msg`, `.empty-state`
- 动画：`fadeIn`, `slideUp`, `spin`, `pulse`, `blink`
- 响应式断点：< 768px (手机), 768-1024px (平板), > 1024px (桌面)

## 环境变量

| 变量                    | 默认值                     | 说明                 |
| ----------------------- | -------------------------- | ---------------------- |
| `VITE_API_BASE_URL`     | `/api/v1`                  | 前端 API 请求基础路径  |
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8000`    | Vite 代理后端目标地址  |

## 注意事项

- SSE 使用原始 `fetch` + `ReadableStream` 而非标准 `EventSource`（需要 POST + JSON body）
- 推荐反馈按钮仅在有 `recommend_books` 工具调用结果时显示
- 测试账号提示仅在开发模式 (`import.meta.env.DEV`) 显示
- 上下文开关默认开启（`keepContext = true`），保留单会话内对话历史
- 游客模式自动生成 `guest-<randomHex>` 会话 ID，不持久化到服务端

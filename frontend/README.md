# Frontend — AI 图书馆智能系统

基于 Vue 3 + Vite + Pinia 的智能图书馆前端。

## 技术栈

| 层       | 技术                                        |
| -------- | ------------------------------------------- |
| 框架     | Vue 3（Composition API，`<script setup>`）  |
| 构建     | Vite 8（需要 Node.js **20.19+**）           |
| 状态     | Pinia 3                                     |
| 路由     | Vue Router 4（`createWebHistory`）          |
| HTTP     | Axios（REST）+ 原生 `fetch`（SSE 流）       |
| 渲染     | markdown-it + highlight.js                  |
| 样式     | CSS 自定义属性 + scoped styles              |
| 包管理器 | **npm**（`packageManager: npm@12.0.2`）     |

> 请统一使用 npm：`package-lock.json` 是唯一的锁文件（历史遗留的 `pnpm-lock.yaml` 已删除，避免两者冲突）。

## 快速启动

```bash
cd frontend
npm ci                # 按 package-lock.json 安装
npm run dev           # http://localhost:5173
npm run build         # 生产构建 → dist/
npm run preview       # 本地预览构建产物
npm run format        # Prettier 格式化
npm run format:check  # Prettier 检查
```

开发模式下 Vite 会把 `/api` 代理到 `VITE_API_PROXY_TARGET`（见 `.env.development`）；生产构建则通过 `VITE_API_BASE_URL` 指向后端。

## 项目结构

```
frontend/
├── package.json
├── vite.config.js
├── index.html                      # 入口 HTML (zh-CN)
├── nginx.example.conf              # 生产静态站点 + /api 反代示例
├── .env.example / .env.development
└── src/
    ├── main.js                     # Vue 初始化
    ├── App.vue                     # 根组件 → AppLayout
    ├── config.js                   # 全局配置（API 基础路径/超时/重试）
    ├── style.css                   # 全局设计系统（CSS 变量 + 工具类）
    ├── assets/                     # 静态图片资源
    ├── router/
    │   └── index.js                # 9 条路由记录 + beforeEach 守卫
    ├── stores/
    │   ├── auth.js                 # 认证（token/user/login/logout）
    │   ├── chat.js                 # 聊天（sessions/messages/SSE 流状态/keepContext/游客会话）
    │   ├── books.js                # 图书搜索
    │   ├── borrowing.js            # 借阅记录
    │   └── knowledge.js            # 知识库 CRUD
    ├── api/
    │   ├── client.js               # Axios 实例（拦截器 / 401 处理 / 自动重试）
    │   ├── auth.js                 # POST /auth/login
    │   ├── books.js                # GET /books/*
    │   ├── borrowing.js            # GET /borrowing/my
    │   ├── chat.js                 # 会话 CRUD + SSE 流式 sendMessage
    │   ├── knowledge.js            # 知识库 CRUD + 上传/导入/索引
    │   ├── memory.js               # 记忆/画像/反馈/重置
    │   └── regulations.js          # 规章 CRUD + 重建索引
    ├── views/                      # 6 个页面组件
    │   ├── ChatView.vue            # /chat（核心：对话 + 记忆面板）
    │   ├── BookSearchView.vue      # /books
    │   ├── BorrowingView.vue       # /borrowing
    │   ├── RegulationView.vue      # /regulations
    │   ├── KnowledgeManageView.vue # /knowledge（admin）
    │   └── AdminDashboard.vue      # /admin（admin）
    ├── components/
    │   ├── layout/
    │   │   ├── AppLayout.vue       # 全局布局（SideBar + NavBar + router-view）
    │   │   ├── NavBar.vue          # 顶部导航；登录弹窗由 ?login=1 触发
    │   │   └── SideBar.vue         # 左侧菜单（按角色过滤）
    │   ├── common/
    │   │   ├── AppIcon.vue         # 内联 SVG 图标
    │   │   ├── ConfirmDialog.vue   # 通用确认模态框
    │   │   ├── AdminFormModal.vue  # 管理员 CRUD 模态表单
    │   │   └── LoginModal.vue      # 登录弹窗（真正的登录入口）
    │   ├── chat/
    │   │   ├── MessageList.vue     # 消息容器（欢迎屏/加载/自动滚动）
    │   │   ├── ChatBubble.vue      # 单条消息（工具调用/源引用/推荐反馈）
    │   │   ├── ChatInput.vue       # 输入框（Enter 发送）
    │   │   ├── MarkdownContent.vue # Markdown 渲染
    │   │   ├── StreamingText.vue   # 流式文本 + 光标
    │   │   ├── ToolCallCard.vue    # 工具调用卡片（TOOL_META 与后端工具名对应）
    │   │   ├── StepIndicator.vue   # 处理步骤胶囊
    │   │   └── MemoryPanel.vue     # 长期记忆侧边面板
    │   └── knowledge/
    │       ├── PdfUploadDialog.vue     # PDF 上传（含文档精炼选项）
    │       └── WechatImportDialog.vue  # 微信文章导入
    └── utils/
        └── markdown.js             # markdown-it 实例配置
```

## 路由 & 权限

`src/router/index.js` 中共 **9 条路由记录**，对应 **6 个页面组件**：

| 路径               | 页面                | 认证 | 管理员 | 说明                                |
| ------------------ | ------------------- | ---- | ------ | ----------------------------------- |
| `/login`           | —（重定向）         | —    | —      | 直接 `redirect: '/chat'`            |
| `/`                | —（重定向）         | —    | —      | 直接 `redirect: '/chat'`            |
| `/chat`            | ChatView            | 可选 | —      | 核心对话页（游客可用）              |
| `/knowledge`       | KnowledgeManageView | 是   | 是     | 知识库管理                          |
| `/books`           | BookSearchView      | 可选 | —      | 图书搜索                            |
| `/borrowing`       | BorrowingView       | 是   | —      | 个人借阅记录                        |
| `/regulations`     | RegulationView      | 可选 | —      | 规章查看；管理员额外有增删改        |
| `/admin`           | AdminDashboard      | 是   | 是     | 系统统计与管理                      |
| `/:pathMatch(.*)*` | —                   | —    | —      | 未匹配 → `/chat`                    |

> 没有独立的登录页面组件：`/login` 只是重定向到 `/chat`。真正的登录 UI 是 `components/common/LoginModal.vue`，由 `NavBar.vue` 在查询参数出现 `?login=1` 时弹出（路由守卫在需要认证时正是跳转到 `/chat?login=1`）。

路由守卫（`beforeEach`）行为：

- `meta.requiresAuth` 且无 token → `next('/chat?login=1')`
- `meta.requiresAdmin` 且 `user.role !== 'admin'` → `next('/chat')`

### 侧边栏可见性

`SideBar.vue` 定义了 6 个菜单项（`/chat`、`/knowledge`、`/books`、`/borrowing`、`/regulations`、`/admin`），按角色过滤：

| 角色              | 可见菜单项                                                        |
| ----------------- | ----------------------------------------------------------------- |
| 游客（未登录）    | 智能对话、图书检索、规章查询（3 项）                              |
| 学生（已登录）    | 智能对话、图书检索、借阅记录、规章查询（4 项）                    |
| 管理员            | 智能对话、知识库、图书检索、借阅记录、规章查询、管理仪表盘（6 项） |

## 认证流程

1. `LoginModal` → `POST /auth/login`（`multipart/form-data`，不是 JSON）→ 获取 JWT + user info
2. 存储到 `localStorage`（`auth_token`、`auth_user`）
3. Axios 请求拦截器自动注入 `Authorization: Bearer <token>`
4. SSE 走原生 `fetch`，手动从 `localStorage` 读取 token
5. 401 响应 → 清除存储并跳转登录
6. 路由守卫检查 token 与 role

## SSE 流式协议

聊天消息通过 `POST /api/v1/chat/messages` 发送，前端使用 `fetch` + `ReadableStream` 手动解析 SSE 行缓冲（不是 `EventSource`，因为需要 POST + JSON body），每条消息一个 `AbortController`。

| 事件类型      | 数据                                          | 触发                                    |
| ------------- | --------------------------------------------- | --------------------------------------- |
| `metadata`    | `{ session_id, status? }`                     | 流开始                                  |
| `token`       | `{ text }`                                    | LLM 输出 token                          |
| `tool_call`   | `{ tool, args, status }`                      | 工具调用开始                            |
| `tool_result` | `{ tool, content }`                           | 工具调用结束                            |
| `sources`     | `{ items: [{index, title, score, entry_id, source, category}] }` | RAG 检索命中时（**在 `done` 之前**，且仅在非空时发送） |
| `error`       | `{ detail }`                                  | 错误                                    |
| `done`        | `{ full_response }`                           | 流完成（后端已落库）                    |

> **`sources` 的顺序要求**：前端在 `onDone` 里把 `st.sources` 挂到助手消息上，因此
> `sources` 必须早于 `done` 到达，否则引用面板会丢失。
>
> **持久化**：引用会写入 `chat_messages.sources`（JSON 列），`GET /chat/sessions/{id}/messages`
> 会把它们放进每条消息的 `sources` 字段。历史消息因此无需重放 SSE 也能显示引用
> （`ChatBubble` 读取 `message.sources || ragSources`）。

## 环境变量

| 变量                    | 默认值                     | 说明                                             |
| ----------------------- | -------------------------- | ------------------------------------------------ |
| `VITE_API_BASE_URL`     | `/api/v1`                  | 前端 API 请求基础路径（`src/config.js` 读取）    |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000`    | Vite 开发代理的后端目标（`vite.config.js` 读取） |

仓库中的 `.env.example` 与 `.env.development` 均将 `VITE_API_PROXY_TARGET` 写为 `http://127.0.0.1:8000`；未设置时代码内回退值是 `http://localhost:8000`。

## 注意事项

- SSE 使用原生 `fetch` + `ReadableStream`，而非标准 `EventSource`（需要 POST + JSON body）。
- 推荐反馈按钮仅在本次回答中出现 `recommend_books` 工具调用结果时显示。
- 测试账号提示仅在开发模式（`import.meta.env.DEV`）显示。
- 上下文开关默认开启（`keepContext = true`），对应后端 `MessageRequest.keep_context` 默认值 `true`。
- 游客模式自动生成 `guest-<randomHex>` 会话 ID，不持久化到服务端。
- 生产部署需为静态站点配置 history 回退（`try_files $uri $uri/ /index.html;`），可直接参考 `nginx.example.conf`。

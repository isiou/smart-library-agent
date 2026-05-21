---
name: frontend-dev
description: Vue 3 + Vite + Pinia 前端开发指南，含页面添加、SSE流式协议、Auth流程、样式系统
---

## Commands

```bash
npm run dev      # Vite dev server (localhost:5173)
npm run build    # Production build
npm run format   # Prettier format
npm run preview  # Preview production build
```

## Adding a new page

1. Create view in `src/views/` (Composition API + `<script setup>`)
2. Add route in `src/router/index.js` with meta guards (`requiresAuth`, `requiresAdmin`)
3. Add API module in `src/api/` if needed
4. Create Pinia store in `src/stores/` if shared state needed
5. Add sidebar entry in `src/components/layout/SideBar.vue`

## SSE Streaming (Chat)

- Uses raw `fetch` + `ReadableStream`, not standard `EventSource`
- `AbortController` per message for cancellation
- Events: `token`, `tool_call`, `tool_result`, `sources`, `done`, `error`, `metadata`
- Manual line-buffer parsing in `src/api/chat.js::sendMessage()`

## API Client

- Axios instance in `src/api/client.js`:
  - Auto `Authorization: Bearer` from localStorage
  - 401 auto-redirect to `/login`
  - 3x retry for idempotent methods (GET, HEAD, OPTIONS, PUT, DELETE)
- Guest mode: auto `guest-<randomHex>` session ID

## Auth Flow

- Login: `POST /auth/login` with `multipart/form-data` (OAuth2PasswordRequestForm), **not JSON**
- Token + user in `localStorage` (`auth_token`, `auth_user`)
- Route guard reads localStorage; `requiresAdmin` checks `user.role === "admin"`

## Styling

- CSS custom properties (light/dark theme), scoped styles
- Responsive: <768px mobile, 768-1024px tablet, >1024px desktop

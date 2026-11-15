import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发服务器把 `/api` 反向代理到后端，避免浏览器直连 8000 端口时的 CORS。
// 目标地址优先取 `.env.development` 的 `VITE_API_PROXY_TARGET`（当前是
// http://127.0.0.1:8000），代码里的默认值只在该变量缺失时生效。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    server: {
      proxy: {
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://localhost:8000',
          changeOrigin: true,
          // TTS 走同源 WebSocket，代理需要转发 Upgrade 头。
          ws: true,
        },
      },
    },
  }
})

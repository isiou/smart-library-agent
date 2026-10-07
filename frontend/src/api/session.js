/**
 * 登录过期（401）的统一处理入口。
 *
 * axios 拦截器与原生 fetch 的 SSE 通道原先各自直接清 `localStorage`，却不动 Pinia
 * 里的 auth store —— 于是界面继续显示「已登录」、登录框不弹（`/login` 直接跳回
 * `/chat`）、对话静默降级成游客态（回答照常流式，但什么都不保存）。
 * 现在所有路径都走这里，让 store、存储与路由三者保持一致。
 *
 * 存储键名集中在 `utils/session.js`，本模块不再直接拼键名。
 */
import { clearSession } from '../utils/session'

export async function handleUnauthorized() {
  clearSession()

  try {
    // 动态导入避免循环依赖：auth store 与它的依赖会反过来引用本模块。
    const { useAuthStore } = await import('../stores/auth')
    useAuthStore().logout()
  } catch {
    // store 尚未就绪（极早期启动）—— 存储已清空，足够。
  }

  try {
    const { default: router } = await import('../router')
    // `?login=1` 才是真正拉起登录框的入口；裸 `/login` 只是跳回 /chat，用户看不到任何东西。
    if (router.currentRoute.value.path !== '/chat') {
      await router.push({ path: '/chat', query: { login: '1' } })
    } else {
      await router.replace({ path: '/chat', query: { login: '1' } })
    }
  } catch {
    // 路由不可用 —— 下一次导航本来也还是未登录状态。
  }
}

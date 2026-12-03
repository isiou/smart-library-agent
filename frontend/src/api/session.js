/**
 * 登录过期（401）的统一处理入口：所有路径都经此清凭据，让 store、存储与路由保持一致。
 *
 * 只清 `localStorage` 而不动 Pinia 的 auth store 会导致界面继续显示「已登录」、
 * 登录框不弹（`/login` 直接跳回 `/chat`）、对话静默降级成游客态
 * （回答照常流式，但什么都不保存）；三条路径必须一起清。
 *
 * 存储键名集中在 `utils/session.js`，本模块不直接拼键名。
 */
import { clearSession, getToken } from '../utils/session'

export async function handleUnauthorized(requestToken, { reason } = {}) {
  // 旧请求的 401 不能清掉换号后刚刚建立的新会话。空值也参与比较：
  // 无 token 时发出的请求迟到 401，不能把之后建立的登录态清掉。
  if ((requestToken || '') !== (getToken() || '')) return
  // 区分两种 401 的文案：本地本来就没有 token（如游客点开了需要登录的引用），
  // 说「过期」是语义错误；只有已登录态的凭据失效才叫过期。
  const hadToken = Boolean(getToken())
  clearSession()

  try {
    // 动态导入避免循环依赖：auth store 与它的依赖会反过来引用本模块。
    const { useAuthStore } = await import('../stores/auth')
    useAuthStore().logout()
  } catch {
    // store 尚未就绪（极早期启动）—— 存储已清空，足够。
  }

  try {
    // 401 时 ChatView 可能没挂载（用户在别的页面过期）；它的登录 watcher 不会触发，
    // 旧会话与缓存消息会留在 Pinia 里。这里主动清掉，避免跳回 /chat 后先渲染上一位用户的内容。
    const { useChatStore } = await import('../stores/chat')
    useChatStore().clearLocalSessions()
  } catch {
    // store 尚未就绪或没有活跃 Pinia。
  }

  try {
    const { default: router } = await import('../router')
    // `?login=1` 才是真正拉起登录框的入口；裸 `/login` 只是跳回 /chat，用户看不到任何东西。
    const current = router.currentRoute.value
    // reason 由调用方显式指定优先（如改密后的主动登出）；否则按"是否持有过
    // token"区分：无 token → required（该功能需要登录），有 token → expired。
    // 只描述账号状态，不泄露后端权限细节。
    const finalReason = reason || (hadToken ? 'expired' : 'required')
    const query = { login: '1', reason: finalReason }
    if (current.path !== '/chat') query.redirect = current.fullPath
    if (current.path !== '/chat') {
      await router.push({ path: '/chat', query })
    } else {
      await router.replace({ path: '/chat', query })
    }
  } catch {
    // 路由不可用 —— 下一次导航本来也还是未登录状态。
  }
}

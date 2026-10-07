/**
 * 会话存储的唯一入口：`auth_token` / `auth_user` 两个键只在这里出现。
 *
 * 此前 4 处各自直接读写 `localStorage`（axios 请求拦截器、SSE 请求头、401 处理、
 * 路由守卫），键名写错一处不会报错，只会静默读不到凭据 —— 表现为「已登录却处处
 * 401」或「游客态却带着旧 token」。集中之后键名只有一处可改。
 *
 * 纯模块，不依赖 Vue / Pinia：路由守卫在任何组件挂载之前就要用它。
 */
const TOKEN_KEY = 'auth_token'
const USER_KEY = 'auth_user'

/** 读取 bearer token；未登录返回 null。 */
export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

/** 读取登录用户对象；缺失或内容损坏时返回 null（坏 JSON 不该让页面崩掉）。 */
export function getUser() {
  const raw = localStorage.getItem(USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) || null
  } catch {
    return null
  }
}

/** 写入 token 与用户对象；某项传空值表示清除该项。 */
export function setSession(token, user) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)

  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
  else localStorage.removeItem(USER_KEY)
}

/** 清除会话（登出、401 过期）。 */
export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

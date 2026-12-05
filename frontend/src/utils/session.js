/** 会话存储的唯一入口：`auth_token` / `auth_user` 两个键只在这里出现，键名只有一处可改 */
const TOKEN_KEY = 'auth_token'
const USER_KEY = 'auth_user'

/** 读取 bearer token；未登录返回 null */
export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

/** 读取登录用户对象；缺失或内容损坏时返回 null（坏 JSON 不该让页面崩掉） */
export function getUser() {
  const raw = localStorage.getItem(USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) || null
  } catch {
    return null
  }
}

/** 写入 token 与用户对象；某项传空值表示清除该项 */
export function setSession(token, user) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)

  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
  else localStorage.removeItem(USER_KEY)
}

/** 清除会话（登出、401 过期） */
export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

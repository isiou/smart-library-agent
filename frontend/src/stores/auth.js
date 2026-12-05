/** 登录态：token 与用户对象 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as authApi from '../api/auth'
import { clearSession, getToken, getUser, setSession } from '../utils/session'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(getToken())
  const user = ref(getUser())

  const isAuthenticated = computed(() => !!token.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const displayName = computed(() => user.value?.full_name || user.value?.username || '')

  /** 登录信息 */
  async function login(username, password) {
    const response = await authApi.login(username, password)
    token.value = response.access_token
    user.value = response.user
    setSession(response.access_token, response.user)
    return response
  }

  /** logout信息 */
  function logout() {
    token.value = null
    user.value = null
    clearSession()
  }

  /** 合并并持久化用户资料；登录响应、个人资料面板与 401 之外的资料刷新共用 */
  function updateUser(patch) {
    user.value = { ...(user.value || {}), ...(patch || {}) }
    setSession(getToken(), user.value)
    return user.value
  }

  /** 刷新用户信息 */
  async function refreshUser() {
    const data = await authApi.getMe()
    updateUser(data)
    return data
  }

  // 另一个标签页登录/登出后，storage 事件只在其它标签页触发；同步一份到本页的 store， 否则侧栏与顶栏会继续显示旧身份，直到刷新或下一次 401
  /** 同步Storage信息 */
  function syncFromStorage() {
    token.value = getToken()
    user.value = getUser()
  }

  if (typeof window !== 'undefined') {
    window.addEventListener('storage', syncFromStorage)
  }

  return { token, user, isAuthenticated, isAdmin, displayName, login, logout, updateUser, refreshUser }
})

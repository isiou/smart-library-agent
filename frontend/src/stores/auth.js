import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as authApi from '../api/auth'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('auth_token') || null)
  let parsedUser = null
  try {
    parsedUser = JSON.parse(localStorage.getItem('auth_user') || 'null')
  } catch {
    parsedUser = null
  }
  const user = ref(parsedUser)

  const isAuthenticated = computed(() => !!token.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const username = computed(() => user.value?.username || '')
  const displayName = computed(() => user.value?.full_name || user.value?.username || '')

  async function login(username, password) {
    const response = await authApi.login(username, password)
    token.value = response.access_token
    user.value = response.user
    localStorage.setItem('auth_token', response.access_token)
    localStorage.setItem('auth_user', JSON.stringify(response.user))
    return response
  }

  function logout() {
    token.value = null
    user.value = null
    localStorage.removeItem('auth_token')
    localStorage.removeItem('auth_user')
  }

  return { token, user, isAuthenticated, isAdmin, username, displayName, login, logout }
})

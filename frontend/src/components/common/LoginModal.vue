<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import AppIcon from './AppIcon.vue'

const emit = defineEmits(['close'])

const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

const username = ref('')
const password = ref('')
const error = ref('')
const loading = ref(false)

function handleEsc(e) {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => document.addEventListener('keydown', handleEsc))
onUnmounted(() => document.removeEventListener('keydown', handleEsc))

async function handleLogin() {
  if (!username.value.trim() || !password.value.trim()) {
    error.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  error.value = ''
  try {
    await authStore.login(username.value.trim(), password.value)
    // Reset chat state: clear guest data, then reload for authenticated user
    chatStore.deleteAllSessions()
    emit('close')
  } catch (e) {
    let msg = e.response?.data?.detail || '登录失败，请检查用户名和密码'
    if (msg === 'Incorrect username or password') {
      msg = '用户名或密码错误'
    }
    error.value = msg
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal-panel login-panel">
      <button class="modal-close" @click="emit('close')">
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <line x1="18" y1="6" x2="6" y2="18" />
          <line x1="6" y1="6" x2="18" y2="18" />
        </svg>
      </button>
      <div class="login-header">
        <h2>登录</h2>
        <p class="login-subtitle">AI 图书馆智能助手</p>
      </div>
      <form @submit.prevent="handleLogin" class="login-form">
        <div class="form-group">
          <label for="login-username">用户名</label>
          <input
            id="login-username"
            v-model="username"
            class="form-input"
            placeholder="请输入用户名"
            autocomplete="username"
          />
        </div>
        <div class="form-group">
          <label for="login-password">密码</label>
          <input
            id="login-password"
            v-model="password"
            type="password"
            class="form-input"
            placeholder="请输入密码"
            autocomplete="current-password"
          />
        </div>
        <div v-if="error" class="notice-banner error" style="gap: 8px; padding: 10px 14px">
          <AppIcon name="alert-circle" :size="16" style="flex-shrink: 0" />
          <span style="flex: 1">{{ error }}</span>
        </div>
        <button type="submit" class="btn btn-primary login-btn" :disabled="loading">
          {{ loading ? '登录中...' : '登录' }}
        </button>
      </form>
    </div>
  </div>
</template>

<style scoped>
.modal-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay-bg);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  animation: fadeIn 0.15s ease;
}

.login-panel {
  position: relative;
  width: 380px;
  max-width: 90vw;
  padding: var(--space-8);
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  animation: slideUp 0.2s ease;
}

.modal-close {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
  background: none;
  border: none;
  cursor: pointer;
  color: var(--color-text-muted);
  padding: 4px;
  border-radius: var(--radius-sm);
}
.modal-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.login-header {
  text-align: center;
  margin-bottom: var(--space-5);
}
.login-header h2 {
  font-size: var(--text-xl);
  font-weight: 600;
  margin-bottom: var(--space-1);
}
.login-subtitle {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.login-btn {
  width: 100%;
  margin-top: var(--space-2);
}
</style>

<script setup>
/**
 * 登录弹窗。外壳（遮罩 / z-index / 点遮罩与 Esc 关闭）来自 `BaseModal`，
 * 这里只保留表单与登录后的状态处理。
 *
 * 登录成功后只清本地会话：身份换了，游客的本地历史不该留在界面上。
 * 绝不能调 `deleteAllSessions()` —— 那会打端点把该账号的全部云端历史删掉，
 * 每次登录都会清空一次。
 */
import { ref } from 'vue'
import { extractErrorMessage } from '../../api/client'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import BaseModal from './BaseModal.vue'

const emit = defineEmits(['close'])

const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

const username = ref('')
const password = ref('')
const error = ref('')
const loading = ref(false)

async function handleLogin() {
  if (!username.value.trim() || !password.value.trim()) {
    error.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  error.value = ''
  try {
    await authStore.login(username.value.trim(), password.value)
    // 身份已变化：只丢弃游客的本地状态。这里不能调 deleteAllSessions()，
    // 那会打端点把该账号的全部历史删掉。
    chatStore.clearLocalSessions()
    emit('close')
  } catch (e) {
    error.value = extractErrorMessage(e, '登录失败，请检查用户名和密码')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <BaseModal title="登录" max-width="min(380px, 90vw)" @close="emit('close')">
    <template #header>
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
    </template>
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
      <div v-if="error" class="status-msg error">{{ error }}</div>
      <button type="submit" class="btn btn-primary login-btn" :disabled="loading">
        {{ loading ? '登录中...' : '登录' }}
      </button>
    </form>
  </BaseModal>
</template>

<style scoped>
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

<script setup>
/**
 * 登录弹窗。外壳（遮罩 / z-index / Esc 关闭 / 焦点陷阱）来自 `BaseModal`，
 * 这里只保留表单与登录后的状态处理。点遮罩不会关闭弹窗。
 *
 * 登录成功后只清本地会话：身份换了，游客的本地历史不该留在界面上。
 * 绝不能调 `deleteAllSessions()` —— 那会打端点把该账号的全部云端历史删掉，
 * 每次登录都会清空一次。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '../../api/client'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import { safeInternalPath } from '../../utils/url'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

const emit = defineEmits(['close'])

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

const username = ref('')
const password = ref('')
const passwordVisible = ref(false)
const usernameInput = ref(null)
const error = ref('')
const loading = ref(false)

// 被守卫拦下时给一句可解释的原因，而不是莫名弹回对话页。
// reason 只描述账号状态，不带权限细节（后台对非管理员刻意返回 404 而非 403）。
const loginReason = computed(() => {
  const reason = String(route.query?.reason || '')
  if (reason === 'expired') return '登录状态已过期，请重新登录'
  if (reason === 'required') return '该功能需要登录，登录后会自动返回原页面'
  return ''
})
// 登录请求进行中用户按 Esc / 关闭按钮时，请求仍会返回。此时不能再把已经离开
// 弹窗的用户按 redirect 拽走。
let active = true
onBeforeUnmount(() => {
  active = false
})

onMounted(() => {
  // BaseModal 默认把焦点交给第一个可聚焦元素（关闭按钮），登录框应当落在用户名上。
  usernameInput.value?.focus()
})

// 用户开始修正输入时收起旧错误，避免错误文案与当前输入脱节。
watch([username, password], () => {
  if (error.value) error.value = ''
})

function togglePassword() {
  passwordVisible.value = !passwordVisible.value
}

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
    if (!active) return
    const redirect = safeInternalPath(route.query?.redirect)
    if (redirect) {
      await router.replace(redirect)
    }
    emit('close')
  } catch (e) {
    // 登录端点的 401 只表示凭据不对。文案由界面决定，不直接透出后端的 detail ——
    // 后端措辞或语言变化时，登录框不会跟着显示英文。
    error.value =
      e?.response?.status === 401
        ? '用户名或密码错误'
        : extractErrorMessage(e, '登录失败，请检查用户名和密码')
    // 提交按钮在加载中会被禁用，焦点随之落到 body；失败后把焦点送回用户名，
    // 键盘用户可以直接重试。
    await nextTick()
    usernameInput.value?.focus()
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <BaseModal title="登录" max-width="min(400px, 90vw)" @close="emit('close')">
    <template #header>
      <button type="button" class="modal-close" aria-label="关闭" @click="emit('close')">
        <AppIcon name="x" :size="18" />
      </button>
      <div class="login-header">
        <span class="login-mark" aria-hidden="true">
          <AppIcon name="book-open" :size="24" />
        </span>
        <h2>登录</h2>
        <p class="login-subtitle">馆藏检索 · 规章查询 · 阅读服务</p>
        <p v-if="loginReason" class="login-reason" role="status">{{ loginReason }}</p>
      </div>
    </template>
    <form class="login-form" :aria-busy="loading" @submit.prevent="handleLogin">
      <div class="form-group">
        <label for="login-username">用户名</label>
        <input
          id="login-username"
          ref="usernameInput"
          v-model="username"
          class="form-input"
          placeholder="请输入用户名"
          autocomplete="username"
          autocapitalize="off"
          spellcheck="false"
          :aria-invalid="error ? 'true' : undefined"
          :aria-describedby="error ? 'login-error' : undefined"
        />
      </div>
      <div class="form-group">
        <label for="login-password">密码</label>
        <div class="password-field">
          <input
            id="login-password"
            v-model="password"
            :type="passwordVisible ? 'text' : 'password'"
            class="form-input"
            placeholder="请输入密码"
            autocomplete="current-password"
            :aria-invalid="error ? 'true' : undefined"
            :aria-describedby="error ? 'login-error' : undefined"
          />
          <button
            type="button"
            class="password-toggle"
            :aria-label="passwordVisible ? '隐藏密码' : '显示密码'"
            :aria-pressed="passwordVisible"
            @click="togglePassword"
          >
            <AppIcon :name="passwordVisible ? 'eye-off' : 'eye'" :size="18" />
          </button>
        </div>
      </div>
      <div v-if="error" id="login-error" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="alert-circle" :size="16" />
          <span>{{ error }}</span>
        </span>
      </div>
      <button type="submit" class="btn btn-primary login-btn" :disabled="loading">
        <AppIcon v-if="loading" name="loader" :size="16" />
        {{ loading ? '登录中…' : '登录' }}
      </button>
    </form>
  </BaseModal>
</template>

<style scoped>
.modal-close {
  position: absolute;
  top: var(--space-2);
  right: var(--space-2);
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: none;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}
.modal-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.login-header {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  margin-bottom: var(--space-5);
}
.login-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  margin-bottom: var(--space-3);
  border-radius: var(--radius-lg);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}
.login-header h2 {
  font-size: var(--text-display-sm);
  font-weight: var(--weight-regular);
  line-height: 1.3;
}
.login-subtitle {
  margin-top: var(--space-1);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.login-reason {
  margin-top: var(--space-2);
  color: var(--color-info-text);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* 表单间距统一由 flex gap 给：.form-group 自带的下外边距会让字段间距翻倍。 */
.login-form .form-group {
  margin-bottom: 0;
}

.password-field {
  position: relative;
}
.password-field .form-input {
  padding-right: 44px;
}
.password-toggle {
  position: absolute;
  top: 50%;
  right: 6px;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}
.password-toggle:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.login-btn {
  width: 100%;
  height: 44px;
  margin-top: var(--space-1);
  font-size: var(--text-base);
}
</style>

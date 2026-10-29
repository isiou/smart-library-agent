<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import LoginModal from '../common/LoginModal.vue'

const props = defineProps({
  sidebarOpen: { type: Boolean, default: false },
})

const emit = defineEmits(['toggle-sidebar'])

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

const showLogin = ref(route.query.login === '1')
watch(
  () => route.query.login,
  (val) => {
    showLogin.value = val === '1'
  },
)

// 页面标题的唯一来源是路由 `meta.title`（见 frontend/README「页面标题」约定）。
// 组件内曾自维护一张路由名 → 标题的副本：新增或改名路由时必然漂移，
// 8 个页面因此落到兜底标题。
const pageTitle = computed(() => route.meta.title || 'AI 图书馆智能系统')

function closeLogin() {
  showLogin.value = false
  // 关掉后把 ?login=1 从地址里去掉：留着它，刷新或分享链接都会重新弹登录框。
  if (route.query.login || route.query.redirect) {
    const query = { ...route.query }
    delete query.login
    delete query.redirect
    router.replace({ path: route.path, query })
  }
}

function handleLogout() {
  authStore.logout()
  // 只清本地。`deleteAllSessions()` 会打端点，虽然此刻 token 已清（当前等同空操作），
  // 但依赖这个先后顺序很脆弱 —— 一旦调整顺序，退出登录就会删掉用户的历史记录。
  chatStore.clearLocalSessions()
  if (route.meta.requiresAuth) {
    router.push('/chat')
  }
}
</script>

<template>
  <header class="navbar">
    <div class="navbar-left">
      <button
        class="hamburger"
        aria-label="菜单"
        aria-controls="app-sidebar"
        :aria-expanded="props.sidebarOpen"
        @click="emit('toggle-sidebar')"
      >
        <span></span>
        <span></span>
        <span></span>
      </button>
      <span class="navbar-title">{{ pageTitle }}</span>
    </div>
    <div class="navbar-right">
      <template v-if="authStore.isAuthenticated">
        <span class="user-name">{{ authStore.displayName }}</span>
        <button class="btn btn-ghost logout-btn" @click="handleLogout">退出</button>
      </template>
      <button v-else class="btn btn-primary btn-sm" @click="showLogin = true">登录</button>
    </div>
  </header>
  <LoginModal v-if="showLogin" @close="closeLogin" />
</template>

<style scoped>
.navbar {
  position: sticky;
  top: 0;
  z-index: var(--z-menu);
  height: var(--navbar-height);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--space-6);
  background: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.navbar-left {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex: 1;
  min-width: 0;
}

.navbar-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-shrink: 0;
}

.user-name {
  font-size: var(--text-sm);
  color: var(--color-text-muted);
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.logout-btn {
  font-size: var(--text-sm);
  padding: 4px 12px;
}

.navbar-title {
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--color-text);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 汉堡菜单按钮 */
.hamburger {
  display: none;
  flex-direction: column;
  gap: 4px;
  padding: 4px;
  border: none;
  background: transparent;
  cursor: pointer;
}

.hamburger span {
  display: block;
  width: 20px;
  height: 2px;
  border-radius: 2px;
  background: var(--color-text);
  transition: all var(--transition-fast);
}

@media (max-width: 1023px) {
  .hamburger {
    display: flex;
  }
}

@media (max-width: 560px) {
  .navbar {
    padding: 0 var(--space-3);
  }

  .navbar-left {
    gap: var(--space-2);
  }

  .navbar-title {
    font-size: var(--text-base);
  }

  .user-name {
    max-width: 72px;
  }
}
</style>

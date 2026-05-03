<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'

defineProps({
  sidebarOpen: { type: Boolean, default: false },
})

const emit = defineEmits(['toggle-sidebar'])

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const pageTitle = computed(() => {
  const titles = {
    chat: '智能对话',
    knowledge: '知识库管理',
    books: '图书检索',
    regulations: '规章查询',
    admin: '管理仪表盘',
    login: '登录',
  }
  return titles[route.name] || 'AI 图书馆'
})

function handleLogout() {
  authStore.logout()
  router.push('/login')
}
</script>

<template>
  <header class="navbar">
    <div class="navbar-left">
      <button class="hamburger" @click="emit('toggle-sidebar')" aria-label="菜单">
        <span></span>
        <span></span>
        <span></span>
      </button>
      <h1>{{ pageTitle }}</h1>
    </div>
    <div v-if="authStore.isAuthenticated" class="navbar-right">
      <span class="user-name">{{ authStore.displayName }}</span>
      <button class="btn btn-ghost logout-btn" @click="handleLogout">退出</button>
    </div>
  </header>
</template>

<style scoped>
.navbar {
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
}

.navbar-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.user-name {
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.logout-btn {
  font-size: var(--text-sm);
  padding: 4px 12px;
}

.navbar h1 {
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--color-text);
}

/* Hamburger */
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
</style>

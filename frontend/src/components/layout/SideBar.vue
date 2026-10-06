<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import AppIcon from '../common/AppIcon.vue'

defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['close'])

const route = useRoute()
const authStore = useAuthStore()

const allNavItems = [
  { path: '/chat', name: 'chat', label: '智能对话', icon: 'message-circle' },
  { path: '/latest-news', name: 'latest-news', label: '最新消息', icon: 'calendar' },
  { path: '/knowledge', name: 'knowledge', label: '知识库', icon: 'book-open', adminOnly: true },
  { path: '/books', name: 'books', label: '图书检索', icon: 'search' },
  { path: '/borrowing', name: 'borrowing', label: '借阅记录', icon: 'file-text', authRequired: true },
  { path: '/regulations', name: 'regulations', label: '规章查询', icon: 'clipboard-list' },
  // 特藏面向所有读者（含游客）—— 地方文献是公共资源
  { path: '/special', name: 'special', label: '特藏数字人文', icon: 'building' },
  { path: '/community', name: 'community', label: '学习社群', icon: 'user', authRequired: true },
  // 空间使用面向所有登录读者（选座参考）—— 游客不可见
  { path: '/space', name: 'space', label: '空间使用', icon: 'map-pin', authRequired: true },
  // 活动中心同样面向所有登录读者：学生只读，管理员在页面内直接编辑
  { path: '/activities', name: 'activities', label: '活动中心', icon: 'calendar', authRequired: true },
  { path: '/insights', name: 'insights', label: '馆藏分析', icon: 'bar-chart', adminOnly: true },
  { path: '/admin', name: 'admin', label: '管理仪表盘', icon: 'bar-chart', adminOnly: true },
]

const navItems = computed(() =>
  allNavItems.filter((item) => {
    if (item.adminOnly && !authStore.isAdmin) return false
    if (item.authRequired && !authStore.isAuthenticated) return false
    return true
  }),
)

function isActive(name) {
  return route.name === name
}
</script>

<template>
  <aside class="sidebar" :class="{ collapsed }">
    <div class="sidebar-brand">
      <AppIcon name="building" :size="22" />
      <span class="brand-text">AI 图书馆</span>
    </div>
    <nav class="sidebar-nav">
      <router-link
        v-for="item in navItems"
        :key="item.name"
        :to="item.path"
        class="nav-item"
        :class="{ active: isActive(item.name) }"
        @click="emit('close')"
      >
        <AppIcon :name="item.icon" :size="18" class="nav-icon" />
        <span class="nav-label">{{ item.label }}</span>
      </router-link>
    </nav>
  </aside>
</template>

<style scoped>
.sidebar {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  width: var(--sidebar-width);
  background: var(--color-surface);
  border-right: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  z-index: 200;
  transition: transform var(--transition-normal);
}

.sidebar-brand {
  height: var(--navbar-height);
  padding: 0 var(--space-5);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
  color: var(--color-primary);
}

.brand-text {
  font-size: var(--text-base);
  font-weight: 700;
  color: var(--color-text);
}

.sidebar-nav {
  flex: 1;
  padding: var(--space-3) 0;
  overflow-y: auto;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: 10px var(--space-5);
  margin: 2px var(--space-3);
  border-radius: var(--radius-md);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  transition: all var(--transition-fast);
}

.nav-item:hover {
  color: var(--color-text);
  background: var(--color-surface-hover);
}

.nav-item.active {
  color: var(--color-primary);
  background: var(--color-primary-light);
}

.nav-icon {
  flex-shrink: 0;
}

@media (max-width: 1023px) {
  .sidebar {
    transform: translateX(-100%);
    box-shadow: var(--shadow-lg);
  }
  .sidebar.collapsed {
    transform: translateX(0);
  }
}

@media (min-width: 1024px) {
  .sidebar {
    transform: translateX(0) !important;
  }
}
</style>

<script setup>
import { useRoute } from 'vue-router'

const route = useRoute()

const navItems = [
  { path: '/chat', name: 'chat', label: '智能对话', icon: '💬' },
  { path: '/knowledge', name: 'knowledge', label: '知识库管理', icon: '📚' },
  { path: '/books', name: 'books', label: '图书检索', icon: '🔍' },
  { path: '/regulations', name: 'regulations', label: '规章查询', icon: '📋' },
  { path: '/admin', name: 'admin', label: '管理仪表盘', icon: '📊' },
]
</script>

<template>
  <aside class="sidebar">
    <div class="sidebar-brand">
      <span class="brand-icon">🏛️</span>
      <span class="brand-text">AI 图书馆</span>
    </div>
    <nav class="sidebar-nav">
      <router-link
        v-for="item in navItems"
        :key="item.name"
        :to="item.path"
        class="nav-item"
        :class="{ active: route.name === item.name }"
      >
        <span class="nav-icon">{{ item.icon }}</span>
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
  width: 220px;
  background: var(--bg-sidebar);
  display: flex;
  flex-direction: column;
  z-index: 100;
}
.sidebar-brand {
  padding: 16px 20px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}
.brand-icon {
  font-size: 24px;
}
.brand-text {
  font-size: 16px;
  font-weight: 600;
  color: #fff;
}
.sidebar-nav {
  flex: 1;
  padding: 12px 0;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 20px;
  color: #94a3b8;
  transition: all 0.15s;
  font-size: 14px;
}
.nav-item:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.08);
}
.nav-item.active {
  color: #fff;
  background: rgba(255, 255, 255, 0.12);
  border-right: 3px solid var(--primary-light);
}
.nav-icon {
  font-size: 18px;
  width: 24px;
  text-align: center;
}
</style>

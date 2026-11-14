<script setup>
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  sidebarOpen: { type: Boolean, default: false },
})

const emit = defineEmits(['toggle-sidebar'])
</script>

<template>
  <!-- 顶栏只在窄屏出现：桌面端的账户与主题控制已经收进侧栏底部，
       主工作区从视口顶部开始，页面标题由各页页头承担。 -->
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
      <span class="navbar-brand">
        <AppIcon name="building" :size="20" />
        <span>AI 图书馆</span>
      </span>
    </div>
  </header>
</template>

<style scoped>
.navbar {
  position: sticky;
  top: 0;
  z-index: var(--z-menu);
  height: var(--navbar-height);
  display: flex;
  align-items: center;
  padding: 0 var(--space-4);
  background: var(--color-nav-bg);
  flex-shrink: 0;
}

.navbar-left {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.navbar-brand {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-nav-text);
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.01em;
}

/* 汉堡菜单按钮 */
.hamburger {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-1);
  border: none;
  background: transparent;
  cursor: pointer;
}

.hamburger span {
  display: block;
  width: 20px;
  height: 2px;
  border-radius: 2px;
  background: var(--color-nav-text);
  transition:
    background var(--transition-fast),
    transform var(--transition-fast);
}

/* 桌面端没有顶栏：侧栏是常驻的，主工作区从视口顶部开始。 */
@media (min-width: 1024px) {
  .navbar {
    display: none;
  }
}
</style>

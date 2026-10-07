<script setup>
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import NavBar from './NavBar.vue'
import SideBar from './SideBar.vue'

const route = useRoute()
const sidebarOpen = ref(false)

function toggleSidebar() {
  sidebarOpen.value = !sidebarOpen.value
}

function closeSidebar() {
  sidebarOpen.value = false
}

// 移动端切路由时收起侧边栏
watch(() => route.path, closeSidebar)
</script>

<template>
  <div class="app-layout">
    <SideBar :collapsed="sidebarOpen" @close="closeSidebar" />
    <div v-if="sidebarOpen" class="sidebar-overlay" @click="closeSidebar"></div>
    <div class="main-area">
      <NavBar :sidebar-open="sidebarOpen" @toggle-sidebar="toggleSidebar" />
      <main class="content" :class="{ 'content--bleed': route.meta.fullBleed }">
        <router-view />
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-layout {
  display: flex;
  min-height: 100vh;
}

.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.content {
  flex: 1;
  padding: var(--space-6);
  max-width: var(--content-max);
  width: 100%;
  margin: 0 auto;
}

/* 需要铺满整块的页面（对话页）在路由上声明 `meta.fullBleed`。
   普通内容页仍受 `--content-max` 约束：正文行长超过一定宽度就难读。
   对话页是例外 —— 它的可用宽度本身就是产品体验的一部分。 */
.content--bleed {
  padding: 0;
  max-width: none;
  display: flex;
  min-height: 0;
}

.content--bleed > * {
  flex: 1;
  min-width: 0;
}

/* 移动端侧边栏遮罩 */
.sidebar-overlay {
  display: none;
}

@media (max-width: 1023px) {
  .sidebar-overlay {
    display: block;
    position: fixed;
    inset: 0;
    background: var(--overlay-bg);
    z-index: 150;
    animation: fadeIn var(--transition-fast) ease;
  }
}

/* 桌面端侧边栏常驻，主内容区让出它的宽度 */
@media (min-width: 1024px) {
  .main-area {
    margin-left: var(--sidebar-width);
  }
}

@media (max-width: 767px) {
  .content {
    padding: var(--space-4);
  }
}
</style>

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

// Close sidebar on route change (mobile)
watch(() => route.path, closeSidebar)
</script>

<template>
  <div class="app-layout">
    <SideBar :collapsed="sidebarOpen" @close="closeSidebar" />
    <div v-if="sidebarOpen" class="sidebar-overlay" @click="closeSidebar"></div>
    <div class="main-area">
      <NavBar :sidebar-open="sidebarOpen" @toggle-sidebar="toggleSidebar" />
      <main class="content">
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

/* Mobile sidebar overlay */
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

/* Push main content when sidebar is visible on desktop */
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

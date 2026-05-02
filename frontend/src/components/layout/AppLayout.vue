<script setup>
import NavBar from './NavBar.vue'
import SideBar from './SideBar.vue'
</script>

<template>
  <div class="app-layout">
    <SideBar />
    <div class="main-area">
      <NavBar />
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
  margin-left: 220px;
}
.content {
  flex: 1;
  padding: 24px;
  max-width: 1200px;
  width: 100%;
}
</style>

<script setup>
import { useRoute } from 'vue-router'
import { computed } from 'vue'

const route = useRoute()
const pageTitle = computed(() => {
  const titles = {
    chat: '智能对话',
    knowledge: '知识库管理',
    books: '图书检索',
    regulations: '规章查询',
    admin: '管理仪表盘',
  }
  return titles[route.name] || 'AI 图书馆'
})
</script>

<template>
  <header class="navbar">
    <h1>{{ pageTitle }}</h1>
  </header>
</template>

<style scoped>
.navbar {
  height: 56px;
  display: flex;
  align-items: center;
  padding: 0 24px;
  background: var(--bg-card);
  border-bottom: 1px solid var(--border);
}
.navbar h1 {
  font-size: 18px;
  font-weight: 600;
  color: var(--text);
}
</style>

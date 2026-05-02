<script setup>
import { ref, onMounted } from 'vue'
import client from '../api/client'

const stats = ref(null)
const loading = ref(true)

onMounted(async () => {
  try {
    const { data } = await client.get('/admin/stats')
    stats.value = data
  } catch (e) {
    console.error(e)
  } finally {
    loading.value = false
  }
})

const cards = [
  { key: 'total_books', label: '图书总数', icon: '📚', color: '#dbeafe' },
  { key: 'total_regulations', label: '规章制度', icon: '📋', color: '#fef3c7' },
  { key: 'total_knowledge', label: '知识条目', icon: '📝', color: '#d1fae5' },
  { key: 'total_sessions', label: '会话数量', icon: '💬', color: '#ede9fe' },
]
</script>

<template>
  <div class="admin-page">
    <div v-if="loading" class="status">加载中...</div>
    <div v-else-if="stats" class="stats-grid">
      <div v-for="card in cards" :key="card.key" class="stat-card" :style="{ '--card-bg': card.color }">
        <div class="stat-icon">{{ card.icon }}</div>
        <div class="stat-value">{{ stats[card.key] }}</div>
        <div class="stat-label">{{ card.label }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.admin-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.status {
  text-align: center;
  color: var(--text-secondary);
  padding: 40px 0;
  font-size: 15px;
}
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 16px;
}
.stat-card {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  box-shadow: var(--shadow);
  text-align: center;
  border-top: 4px solid var(--card-bg, var(--primary));
}
.stat-icon {
  font-size: 32px;
  margin-bottom: 8px;
}
.stat-value {
  font-size: 36px;
  font-weight: 700;
  color: var(--text);
}
.stat-label {
  font-size: 14px;
  color: var(--text-secondary);
  margin-top: 4px;
}
</style>

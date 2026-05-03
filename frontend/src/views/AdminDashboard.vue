<script setup>
import { ref, onMounted } from 'vue'
import client from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'

const stats = ref(null)
const loading = ref(true)
const error = ref(null)

async function fetchStats() {
  loading.value = true
  error.value = null
  try {
    const { data } = await client.get('/admin/stats')
    stats.value = data
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(fetchStats)

const cards = [
  { key: 'total_books', label: '图书总数', icon: 'book-open' },
  { key: 'total_regulations', label: '规章制度', icon: 'clipboard-list' },
  { key: 'total_knowledge', label: '知识条目', icon: 'file-text' },
  { key: 'total_sessions', label: '会话数量', icon: 'message-circle' },
]
</script>

<template>
  <div class="admin-page">
    <div v-if="loading" class="status-msg">加载中...</div>
    <div v-else-if="error" class="status-msg error">
      <span>{{ error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="fetchStats">重试</button>
    </div>
    <div v-else-if="stats" class="stats-grid">
      <div v-for="card in cards" :key="card.key" class="stat-card">
        <AppIcon :name="card.icon" :size="28" class="stat-icon" />
        <div class="stat-value">{{ stats[card.key] || 0 }}</div>
        <div class="stat-label">{{ card.label }}</div>
      </div>
    </div>
    <div v-else class="empty-state">
      <AppIcon name="bar-chart" :size="40" />
      <p>暂无统计数据</p>
    </div>
  </div>
</template>

<style scoped>
.admin-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: var(--space-4);
}

.stat-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-6);
  text-align: center;
  transition: box-shadow var(--transition-fast);
}

.stat-card:hover {
  box-shadow: var(--shadow-md);
}

.stat-icon {
  margin-bottom: var(--space-3);
  color: var(--color-primary);
}
.stat-value {
  font-size: var(--text-3xl);
  font-weight: 700;
  color: var(--color-text);
}
.stat-label {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-top: var(--space-1);
}

@media (max-width: 767px) {
  .stats-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>

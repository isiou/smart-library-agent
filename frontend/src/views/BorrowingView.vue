<script setup>
import { onMounted } from 'vue'
import { useBorrowingStore } from '../stores/borrowing'
import AppIcon from '../components/common/AppIcon.vue'

const store = useBorrowingStore()

onMounted(() => {
  store.fetchRecords()
})

function statusLabel(status) {
  return { borrowed: '借阅中', returned: '已归还', overdue: '已逾期' }[status] || status
}

function statusClass(status) {
  return { borrowed: 'badge-info', returned: 'badge-success', overdue: 'badge-error' }[status] || ''
}

function formatDate(iso) {
  if (!iso) return '—'
  return iso.slice(0, 10)
}
</script>

<template>
  <div class="borrowing-page">
    <div v-if="store.loading" class="status-msg">加载中...</div>

    <div v-else-if="store.error" class="status-msg error">
      {{ store.error }}
      <button class="btn btn-sm btn-secondary" @click="store.fetchRecords()">重试</button>
    </div>

    <div v-else-if="store.records.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="36" />
      <p>暂无借阅记录</p>
    </div>

    <div v-else class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>书名</th>
            <th>作者</th>
            <th class="hide-mobile">借阅日期</th>
            <th>到期日期</th>
            <th class="hide-mobile">归还日期</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="rec in store.records" :key="rec.id" class="hover-row">
            <td class="td-title" :title="rec.book_title" style="font-weight: 500">{{ rec.book_title }}</td>
            <td style="color: var(--color-text-secondary)">{{ rec.book_author || '—' }}</td>
            <td class="hide-mobile" style="color: var(--color-text-secondary)">
              {{ formatDate(rec.borrowed_at) }}
            </td>
            <td
              :class="{ 'text-error': rec.status === 'overdue' }"
              style="color: var(--color-text-secondary)"
            >
              {{ formatDate(rec.due_date) }}
            </td>
            <td class="hide-mobile" style="color: var(--color-text-secondary)">
              {{ formatDate(rec.returned_at) }}
            </td>
            <td>
              <span class="badge" :class="statusClass(rec.status)">{{ statusLabel(rec.status) }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.hover-row:hover {
  background: var(--color-surface-hover);
}

.text-error {
  color: var(--color-error) !important;
  font-weight: 500;
}

@media (max-width: 767px) {
  .borrowing-page {
    padding: var(--space-3);
  }

  .hide-mobile {
    display: none;
  }
}
</style>

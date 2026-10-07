<script setup>
import { onMounted } from 'vue'
import { useBorrowingStore } from '../stores/borrowing'
import AiInsightPanel from '../components/common/AiInsightPanel.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { borrowStatusMeta } from '../utils/displayLabels'
import { formatDate } from '../utils/format'

const store = useBorrowingStore()

onMounted(() => {
  store.fetchRecords()
})
</script>

<template>
  <div class="borrowing-page">
    <!-- 阅读画像放在列表之前：先给解读，再看明细 -->
    <AiInsightPanel scope="reader" hint="点右上角按钮，让 AI 根据你的借阅与偏好写一份阅读画像与建议。" />

    <div v-if="store.loading" class="status-msg">加载中...</div>

    <div v-else-if="store.error" class="status-msg error">
      {{ store.error }}
      <button class="btn btn-sm btn-secondary" @click="store.fetchRecords()">重试</button>
    </div>

    <div v-else-if="store.records.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="36" />
      <p>暂无借阅记录</p>
    </div>

    <div v-else class="records-table">
      <div class="table-header">
        <span class="col-book">书名</span>
        <span class="col-author">作者</span>
        <span class="col-date col-borrowed">借阅日期</span>
        <span class="col-date">到期日期</span>
        <span class="col-date col-returned">归还日期</span>
        <span class="col-status">状态</span>
      </div>
      <div v-for="rec in store.records" :key="rec.id" class="table-row">
        <span class="col-book">{{ rec.book_title }}</span>
        <span class="col-author">{{ rec.book_author || '—' }}</span>
        <span class="col-date col-borrowed">{{ formatDate(rec.borrowed_at) }}</span>
        <span class="col-date" :class="{ overdue: rec.status === 'overdue' }">
          {{ formatDate(rec.due_date) }}
        </span>
        <span class="col-date col-returned">{{ formatDate(rec.returned_at) }}</span>
        <span class="col-status">
          <span class="badge" :class="borrowStatusMeta(rec.status).badge">
            {{ borrowStatusMeta(rec.status).label }}
          </span>
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.borrowing-page > .ai-panel {
  margin-bottom: var(--space-4);
}

.records-table {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.table-header,
.table-row {
  display: grid;
  grid-template-columns: 2fr 1fr 1fr 1fr 1fr 80px;
  gap: var(--space-3);
  padding: 10px var(--space-4);
  align-items: center;
  font-size: var(--text-sm);
}

.table-header {
  background: var(--color-bg);
  color: var(--color-text-muted);
  font-weight: 600;
  border-bottom: 1px solid var(--color-border);
}

.table-row {
  border-bottom: 1px solid var(--color-border-light);
}

.table-row:last-child {
  border-bottom: none;
}

.col-book {
  font-weight: 500;
  color: var(--color-text);
}

.col-author,
.col-date {
  color: var(--color-text-secondary);
}

.col-date.overdue {
  color: var(--color-error);
  font-weight: 500;
}

@media (max-width: 767px) {
  .borrowing-page {
    padding: var(--space-3);
  }

  .table-header,
  .table-row {
    grid-template-columns: 2fr 1fr 80px;
    gap: var(--space-1);
    padding: 8px var(--space-3);
  }

  /* 窄屏只保留书名 / 到期日期 / 状态三列。隐藏的单元格数必须与列数一致：
     少隐藏一个，多出的单元格就会换到第二行，表头与数据行整体错位。 */
  .col-author,
  .col-borrowed,
  .col-returned {
    display: none;
  }
}
</style>

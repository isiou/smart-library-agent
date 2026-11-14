<script setup>
import { onMounted, watch } from 'vue'
import { useBorrowingStore } from '../stores/borrowing'
import { useAuthStore } from '../stores/auth'
import AiInsightPanel from '../components/common/AiInsightPanel.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { borrowStatusMeta } from '../utils/displayLabels'
import { displayBorrowStatus } from '../utils/borrowing'
import { formatDate } from '../utils/format'

const store = useBorrowingStore()
const auth = useAuthStore()

/** 展示用状态：后端不翻转 `overdue`，按本地日历日判断，规则见 `utils/borrowing.js`。 */
function displayStatus(rec) {
  return displayBorrowStatus(rec)
}

// 另一标签页换号后 auth store 会同步，这里必须丢弃上一位用户的记录再重取。
watch(
  () => auth.user?.id || auth.user?.username || '',
  () => {
    store.reset()
    if (auth.isAuthenticated) store.fetchRecords()
  },
)

onMounted(() => {
  if (auth.isAuthenticated) store.fetchRecords()
})
</script>

<template>
  <div class="borrowing-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">个人数据</p>
        <h1>借阅记录</h1>
        <p class="page-subtitle">查看借阅中、逾期与已归还记录</p>
      </div>
    </header>

    <!-- 阅读画像放在列表之前：先给解读，再看明细。没有借阅记录时不邀请生成。 -->
    <AiInsightPanel
      v-if="store.records.length"
      scope="reader"
      hint="点击「生成解读」，根据借阅记录生成阅读分析"
    />

    <div v-if="store.loading" class="status-msg" role="status">加载中…</div>

    <div v-else-if="store.error" class="status-msg error" role="alert">
      {{ store.error }}
      <button class="btn btn-sm btn-secondary" @click="store.fetchRecords()">重试</button>
    </div>

    <div v-else-if="store.records.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="36" />
      <p>暂无借阅记录</p>
      <router-link class="btn btn-secondary btn-sm" to="/books">去馆藏检索</router-link>
    </div>

    <div v-else class="records-table" role="table" aria-label="借阅记录">
      <div class="table-header" role="row">
        <span class="col-book" role="columnheader">书名</span>
        <span class="col-author" role="columnheader">作者</span>
        <span class="col-date col-borrowed" role="columnheader">借阅日期</span>
        <span class="col-date" role="columnheader">到期日期</span>
        <span class="col-date col-returned" role="columnheader">归还日期</span>
        <span class="col-status" role="columnheader">状态</span>
      </div>
      <div v-for="rec in store.records" :key="rec.id" class="table-row" role="row">
        <span class="col-book" role="cell">{{ rec.book_title }}</span>
        <span class="col-author" role="cell">{{ rec.book_author || '—' }}</span>
        <span class="col-date col-borrowed" role="cell">{{ formatDate(rec.borrowed_at) }}</span>
        <span class="col-date" role="cell" :class="{ overdue: displayStatus(rec) === 'overdue' }">
          {{ formatDate(rec.due_date) }}
        </span>
        <span class="col-date col-returned" role="cell">{{ formatDate(rec.returned_at) }}</span>
        <span class="col-status" role="cell">
          <span class="badge" :class="borrowStatusMeta(displayStatus(rec)).badge">
            {{ borrowStatusMeta(displayStatus(rec)).label }}
          </span>
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.borrowing-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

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
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-weight: var(--weight-semibold);
  border-bottom: 1px solid var(--color-border);
}

.table-row {
  border-bottom: 1px solid var(--color-border-light);
}

.table-row:last-child {
  border-bottom: none;
}

.col-book {
  font-weight: var(--weight-medium);
  color: var(--color-text);
}

.col-author,
.col-date {
  color: var(--color-text-secondary);
}

.col-date.overdue {
  color: var(--color-error-text);
  font-weight: var(--weight-medium);
}

@media (max-width: 767px) {
  .borrowing-page {
    padding: var(--space-3);
  }

  .table-header,
  .table-row {
    grid-template-columns: 2fr 1fr 80px;
    gap: var(--space-1);
    padding: var(--space-2) var(--space-3);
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

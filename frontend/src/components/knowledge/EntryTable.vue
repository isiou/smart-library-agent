<script setup>
defineProps({
  entries: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
})
const emit = defineEmits(['edit', 'delete'])

function sourceLabel(source) {
  const map = { manual: '手动', pdf: 'PDF', wechat: '公众号' }
  return map[source] || source
}

function truncate(text, max) {
  if (!text) return ''
  return text.length > max ? text.slice(0, max) + '...' : text
}
</script>

<template>
  <div class="entry-table">
    <div v-if="loading" class="table-status">加载中...</div>
    <table v-else-if="entries.length > 0">
      <thead>
        <tr>
          <th>标题</th>
          <th>内容</th>
          <th>分类</th>
          <th>来源</th>
          <th>向量化</th>
          <th>时间</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="entry in entries" :key="entry.id">
          <td class="col-title">{{ entry.title }}</td>
          <td class="col-content">{{ truncate(entry.content, 80) }}</td>
          <td>{{ entry.category }}</td>
          <td>
            <span class="source-badge" :class="entry.source">{{ sourceLabel(entry.source) }}</span>
          </td>
          <td>
            <span :class="entry.is_vectorized ? 'status-ok' : 'status-pending'">
              {{ entry.is_vectorized ? '✓' : '—' }}
            </span>
          </td>
          <td class="col-date">{{ new Date(entry.created_at).toLocaleDateString('zh-CN') }}</td>
          <td class="col-actions">
            <button class="btn-edit" @click="emit('edit', entry)">编辑</button>
            <button class="btn-delete" @click="emit('delete', entry)">删除</button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-else class="table-empty">暂无知识库条目</div>
  </div>
</template>

<style scoped>
.entry-table {
  background: var(--bg-card);
  border-radius: var(--radius);
  overflow: hidden;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}
th {
  padding: 12px 14px;
  text-align: left;
  font-weight: 600;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg);
  border-bottom: 1px solid var(--border);
}
td {
  padding: 10px 14px;
  border-bottom: 1px solid var(--border);
}
.col-title {
  font-weight: 500;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.col-content {
  color: var(--text-secondary);
  max-width: 240px;
}
.col-date {
  color: var(--text-light);
  font-size: 13px;
  white-space: nowrap;
}
.col-actions {
  white-space: nowrap;
}
.source-badge {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
}
.source-badge.manual {
  background: #dbeafe;
  color: #1e40af;
}
.source-badge.pdf {
  background: #fef3c7;
  color: #92400e;
}
.source-badge.wechat {
  background: #d1fae5;
  color: #065f46;
}
.status-ok {
  color: var(--success);
}
.status-pending {
  color: var(--text-light);
}
.btn-edit,
.btn-delete {
  padding: 4px 10px;
  border: none;
  border-radius: 4px;
  font-size: 12px;
  margin-right: 4px;
}
.btn-edit {
  background: #dbeafe;
  color: #1e40af;
}
.btn-delete {
  background: #fee2e2;
  color: #991b1b;
}
.table-status,
.table-empty {
  padding: 40px;
  text-align: center;
  color: var(--text-light);
  font-size: 14px;
}
</style>

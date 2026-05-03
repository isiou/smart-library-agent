<script setup>
import AppIcon from '../common/AppIcon.vue'

defineProps({
  entries: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  error: { type: String, default: null },
})

const emit = defineEmits(['edit', 'delete', 'retry', 'reindex'])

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
    <div v-if="loading" class="status-msg">加载中...</div>
    <div v-else-if="error" class="status-msg error">
      <span>{{ error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="emit('retry')">重试</button>
    </div>
    <div v-else-if="entries.length === 0" class="empty-state">
      <AppIcon name="file-text" :size="40" />
      <p>暂无知识库条目</p>
    </div>
    <div v-else class="table-wrapper">
      <table>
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
              <span
                class="badge"
                :class="
                  'badge-' +
                  (entry.source === 'wechat' ? 'success' : entry.source === 'pdf' ? 'warning' : 'info')
                "
              >
                {{ sourceLabel(entry.source) }}
              </span>
            </td>
            <td>
              <span v-if="entry.is_vectorized" class="badge badge-success">已索引</span>
              <span v-else class="badge badge-warning">未索引</span>
            </td>
            <td class="col-date">{{ new Date(entry.created_at).toLocaleDateString('zh-CN') }}</td>
            <td class="col-actions">
              <button
                v-if="!entry.is_vectorized"
                class="btn btn-secondary"
                style="padding: 4px 8px; font-size: 11px; margin-right: 4px"
                @click="emit('reindex', entry)"
              >
                索引
              </button>
              <button
                class="btn btn-secondary"
                style="padding: 4px 10px; font-size: 12px; margin-right: 4px"
                @click="emit('edit', entry)"
              >
                编辑
              </button>
              <button
                class="btn btn-ghost"
                style="padding: 4px 10px; font-size: 12px; color: var(--color-error)"
                @click="emit('delete', entry)"
              >
                删除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.entry-table {
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  border: 1px solid var(--color-border);
  overflow: hidden;
}

.table-wrapper {
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-sm);
}

th {
  padding: var(--space-3) var(--space-4);
  text-align: left;
  font-weight: 600;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  background: var(--color-bg);
  border-bottom: 1px solid var(--color-border);
  white-space: nowrap;
}

td {
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--color-border-light);
}

tr:last-child td {
  border-bottom: none;
}

tr:hover td {
  background: var(--color-surface-hover);
}

.col-title {
  font-weight: 500;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-content {
  color: var(--color-text-secondary);
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-date {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}

.col-actions {
  white-space: nowrap;
}

@media (max-width: 767px) {
  .col-content {
    display: none;
  }
}
</style>

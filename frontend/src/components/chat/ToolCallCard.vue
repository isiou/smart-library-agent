<script setup>
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

defineProps({
  toolName: { type: String, default: '' },
  result: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

const expanded = ref(true)

// Tool names must match backend/app/tools/registry.py.
const TOOL_META = {
  get_current_datetime: { icon: 'clock', label: '查询时间' },
  search_books: { icon: 'search', label: '检索图书' },
  get_book_detail: { icon: 'file-text', label: '图书详情' },
  get_book_location: { icon: 'map-pin', label: '查找位置' },
  recommend_books: { icon: 'book-open', label: '推荐图书' },
  search_knowledge_base: { icon: 'clipboard-list', label: '检索知识库/规章' },
  search_books_online: { icon: 'upload-cloud', label: '在线搜索' },
  remember_user_preference: { icon: 'plus', label: '记录偏好' },
  log_recommendation_feedback: { icon: 'check-circle', label: '记录反馈' },
  // Tier 1.1 / 2.5 / 2.7 — keep in sync with the backend registry.
  generate_reading_promotion: { icon: 'send', label: '生成阅读推广' },
  special_collection_search: { icon: 'building', label: '检索特藏' },
  collection_insights: { icon: 'bar-chart', label: '分析馆藏' },
  space_utilization: { icon: 'map-pin', label: '分析空间使用' },
}

function meta(name) {
  return TOOL_META[name] || { icon: 'loader', label: name || '工具调用' }
}

// Format the result text: truncate very long results for better display
function formatResult(text) {
  if (!text) return ''
  return text.length > 1500 ? text.slice(0, 1500) + '\n…(内容已截断)' : text
}
</script>

<template>
  <div class="tool-call-card" :class="{ running }">
    <div class="tool-header" @click="expanded = !expanded">
      <span class="pulse-dot" :class="{ active: running }"></span>
      <AppIcon :name="meta(toolName).icon" :size="14" class="tool-icon" />
      <span class="tool-label">{{ running ? '正在' : '已完成' }}{{ meta(toolName).label }}</span>
      <span v-if="running" class="spinner"></span>
      <AppIcon v-else name="check-circle" :size="14" class="done-icon" />
      <span class="toggle">{{ expanded ? '▾' : '▸' }}</span>
    </div>
    <div v-if="expanded" class="tool-body">
      <pre>{{ formatResult(result) }}</pre>
    </div>
  </div>
</template>

<style scoped>
.tool-call-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
  font-size: var(--text-sm);
  background: var(--color-surface);
  transition: border-color var(--transition-fast);
}

.tool-call-card.running {
  border-color: var(--color-warning);
  border-left: 3px solid var(--color-warning);
}

.tool-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  cursor: pointer;
  user-select: none;
  transition: background var(--transition-fast);
}

.tool-header:hover {
  background: var(--color-surface-hover);
}

.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-border);
  flex-shrink: 0;
}

.pulse-dot.active {
  background: var(--color-warning);
  animation: pulse 1.2s ease-in-out infinite;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.4;
    transform: scale(1.6);
  }
}

.tool-icon {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.tool-label {
  flex: 1;
  font-weight: 500;
  color: var(--color-text);
  font-size: var(--text-sm);
}

.done-icon {
  color: var(--color-success);
  flex-shrink: 0;
}

.toggle {
  color: var(--color-text-muted);
  font-size: 0.75rem;
  flex-shrink: 0;
}

.spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--color-warning);
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
  flex-shrink: 0;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.tool-body {
  padding: 10px 14px;
  background: var(--color-bg);
  border-top: 1px solid var(--color-border);
}

.tool-body pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono), monospace;
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
</style>

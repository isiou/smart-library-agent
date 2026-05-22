<script setup>
import { ref, computed } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  toolName: { type: String, default: '' },
  result: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

const expanded = ref(false)

const TOOL_META = {
  get_current_datetime: { icon: 'clock', label: '查询时间', color: 'neutral' },
  get_my_preferences: { icon: 'user', label: '查询偏好', color: 'teal' },
  search_books: { icon: 'search', label: '检索图书', color: 'blue' },
  get_book_location: { icon: 'map-pin', label: '查找位置', color: 'blue' },
  recommend_books: { icon: 'book-open', label: '推荐图书', color: 'purple' },
  search_knowledge_base: { icon: 'file-text', label: '检索知识库', color: 'green' },
  query_regulations: { icon: 'clipboard-list', label: '查询规章', color: 'orange' },
  search_books_online: { icon: 'upload-cloud', label: '在线搜索', color: 'blue' },
  remember_user_preference: { icon: 'plus', label: '记录偏好', color: 'teal' },
  log_recommendation_feedback: { icon: 'check-circle', label: '记录反馈', color: 'purple' },
}

const meta = computed(
  () =>
    TOOL_META[props.toolName] || { icon: 'loader', label: props.toolName || '工具调用', color: 'neutral' },
)

const statusLabel = computed(() => (props.running ? '执行中' : '已完成'))

function formatResult(text) {
  if (!text) return ''
  return text.length > 1200 ? text.slice(0, 1200) + '\n…(截断)' : text
}
</script>

<template>
  <div class="tool-card" :class="[`tool-${meta.color}`, { running, expanded }]">
    <button class="tool-header" :aria-label="statusLabel" @click="expanded = !expanded">
      <span class="status-badge" :class="{ running }">
        <span v-if="running" class="status-ring"></span>
        <AppIcon v-else name="check-circle" :size="14" />
      </span>
      <AppIcon :name="meta.icon" :size="14" class="tool-icon" />
      <span class="tool-label">{{ meta.label }}</span>
      <span class="tool-status">{{ statusLabel }}</span>
      <span class="expand-arrow" :class="{ open: expanded }">
        <svg
          width="10"
          height="10"
          viewBox="0 0 10 10"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
        >
          <path d="M2 3.5l3 3 3-3" />
        </svg>
      </span>
    </button>
    <div v-if="result" class="tool-body-wrap" :class="{ open: expanded }">
      <div class="tool-body">
        <pre>{{ formatResult(result) }}</pre>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tool-card {
  border-radius: 8px;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  overflow: hidden;
  font-size: var(--text-sm);
  transition:
    border-color 0.2s,
    box-shadow 0.2s;
}

.tool-card.running {
  border-color: var(--color-warning);
  box-shadow: 0 0 0 1px rgba(217, 119, 6, 0.08);
}

.tool-header {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 7px 12px;
  border: none;
  background: transparent;
  color: var(--color-text);
  cursor: pointer;
  font: inherit;
  text-align: left;
  transition: background 0.15s;
}
.tool-header:hover {
  background: var(--color-surface-hover);
}

.status-badge {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  color: var(--color-success);
}
.status-badge.running {
  color: var(--color-warning);
}

.status-ring {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-warning);
  animation: ringPulse 1.4s ease-in-out infinite;
}

@keyframes ringPulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.5;
    transform: scale(1.5);
  }
}

.tool-icon {
  flex-shrink: 0;
  color: var(--color-text-muted);
  opacity: 0.7;
}

.tool-label {
  flex: 1;
  font-weight: 500;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tool-status {
  font-size: 0.7rem;
  color: var(--color-text-muted);
  flex-shrink: 0;
  opacity: 0;
  transition: opacity 0.2s;
}
.tool-card.running .tool-status,
.tool-card:not(.running) .tool-status {
  opacity: 1;
}

.expand-arrow {
  flex-shrink: 0;
  color: var(--color-text-muted);
  transition: transform 0.2s;
  display: flex;
}
.expand-arrow.open {
  transform: rotate(180deg);
}

.tool-body-wrap {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 0.25s ease;
}
.tool-body-wrap.open {
  grid-template-rows: 1fr;
}

.tool-body {
  overflow: hidden;
  border-top: 1px solid var(--color-border);
  background: var(--color-bg);
}

.tool-body pre {
  margin: 0;
  padding: 10px 14px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono), monospace;
  font-size: 0.75rem;
  line-height: 1.6;
  color: var(--color-text-secondary);
}

/* Color accent: left border */
.tool-card {
  border-left: 3px solid var(--color-border);
}
.tool-blue {
  border-left-color: #3b82f6;
}
.tool-green {
  border-left-color: #22c55e;
}
.tool-purple {
  border-left-color: #a855f7;
}
.tool-orange {
  border-left-color: #f59e0b;
}
.tool-teal {
  border-left-color: #14b8a6;
}
.tool-neutral {
  border-left-color: var(--color-text-muted);
}

.tool-card.running.tool-blue {
  border-left-color: #3b82f6;
}
.tool-card.running.tool-green {
  border-left-color: #22c55e;
}
.tool-card.running.tool-purple {
  border-left-color: #a855f7;
}
.tool-card.running.tool-orange {
  border-left-color: #f59e0b;
}
.tool-card.running.tool-teal {
  border-left-color: #14b8a6;
}
.tool-card.running.tool-neutral {
  border-left-color: var(--color-text-muted);
}
</style>

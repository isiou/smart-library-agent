<script setup>
/** 后台长任务的统一状态展示 */
import { computed } from 'vue'

const props = defineProps({
  running: { type: Boolean, default: false },
  statusLabel: { type: String, default: '' },
  elapsed: { type: Number, default: 0 },
  error: { type: String, default: '' },
})

const elapsedText = computed(() => {
  const total = Math.max(0, Math.floor(props.elapsed))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
})
</script>

<template>
  <div v-if="running || error" class="task-status" :class="{ 'task-status--error': !!error }">
    <template v-if="running">
      <span class="task-spinner" aria-hidden="true" />
      <span class="task-status-text" role="status">
        {{ statusLabel || '执行中' }}<span aria-hidden="true"> · 已用时 {{ elapsedText }}</span>
      </span>
    </template>
    <span v-else class="task-status-text" role="alert">{{ error }}</span>
  </div>
</template>

<style scoped>
.task-status {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.task-status--error {
  border-color: var(--color-error);
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.task-status-text {
  font-variant-numeric: tabular-nums;
}

/** 只用全局 spin 与 --duration-spin，组件里不再写第二份 @keyframes */
.task-spinner {
  flex-shrink: 0;
  width: 14px;
  height: 14px;
  border: 2px solid var(--color-border);
  border-top-color: var(--color-primary);
  border-radius: var(--radius-full);
  animation: spin var(--duration-spin) linear infinite;
}
</style>

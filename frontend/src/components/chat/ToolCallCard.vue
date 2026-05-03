<script setup>
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

defineProps({
  toolName: { type: String, default: '' },
  result: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

const expanded = ref(true)
</script>

<template>
  <div class="tool-call-card" :class="{ running }">
    <div class="tool-header" @click="expanded = !expanded">
      <AppIcon v-if="running" name="loader" :size="14" class="tool-icon" />
      <AppIcon v-else name="check-circle" :size="14" class="tool-icon" />
      <span class="tool-label">{{ toolName || '工具调用' }}</span>
      <span v-if="running" class="spinner"></span>
      <span class="toggle">{{ expanded ? '▾' : '▸' }}</span>
    </div>
    <div v-if="expanded" class="tool-body">
      <pre>{{ result }}</pre>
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
  background: var(--color-warning-bg);
}

.tool-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  cursor: pointer;
  user-select: none;
}

.tool-header:hover {
  background: var(--color-surface-hover);
}

.tool-icon {
  font-size: 0.875rem;
}

.tool-label {
  flex: 1;
  font-weight: 500;
  color: var(--color-text);
}

.toggle {
  color: var(--color-text-muted);
  font-size: 0.75rem;
}

.spinner {
  width: 12px;
  height: 12px;
  border: 2px solid var(--color-warning);
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
}

.tool-body {
  padding: 10px 14px;
  background: var(--color-bg);
  border-top: 1px solid var(--color-border);
}

.tool-body pre {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
</style>

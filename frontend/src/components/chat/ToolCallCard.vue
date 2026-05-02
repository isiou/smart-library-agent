<script setup>
import { ref } from 'vue'

defineProps({
  toolName: { type: String, default: '' },
  result: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

const expanded = ref(true)
</script>

<template>
  <div class="tool-call-card">
    <div class="tool-header" :class="{ running }" @click="expanded = !expanded">
      <span class="tool-icon">{{ running ? '⏳' : '🔧' }}</span>
      <span class="tool-label">{{ toolName || '工具调用' }}</span>
      <span v-if="running" class="running-spinner"></span>
      <span class="toggle">{{ expanded ? '▼' : '▶' }}</span>
    </div>
    <div v-if="expanded" class="tool-body">
      <pre>{{ result }}</pre>
    </div>
  </div>
</template>

<style scoped>
.tool-call-card {
  margin: 4px 0;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
  font-size: 13px;
}
.tool-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background: #f0f9ff;
  cursor: pointer;
}
.tool-header.running {
  background: #fefce8;
}
.running-spinner {
  width: 12px;
  height: 12px;
  border: 2px solid var(--warning);
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
  margin-left: auto;
  margin-right: 4px;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
.tool-icon {
  font-size: 14px;
}
.tool-label {
  flex: 1;
  font-weight: 500;
  color: var(--text);
}
.toggle {
  color: var(--text-light);
  font-size: 10px;
}
.tool-body {
  padding: 10px 14px;
  background: var(--bg);
}
.tool-body pre {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'SF Mono', Consolas, monospace;
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.5;
}
</style>

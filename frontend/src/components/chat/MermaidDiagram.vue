<script setup>
/** Mermaid 图表块：懒加载、明暗主题重绘、失败时保留源码 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { renderMermaidSvg } from '../../utils/mermaid'

const props = defineProps({
  code: { type: String, default: '' },
})

const svg = ref('')
const error = ref('')
let request = 0
let onThemeChange = null

/**
 * draw信息
 */
async function draw() {
  const current = ++request
  error.value = ''
  try {
    const next = await renderMermaidSvg(props.code)
    if (current !== request) return
    svg.value = next
  } catch {
    if (current !== request) return
    svg.value = ''
    error.value = '流程图渲染失败，请查看下方源码。'
  }
}

watch(() => props.code, draw)

onMounted(() => {
  draw()
  onThemeChange = () => draw()
  window.addEventListener('themechange', onThemeChange)
})

onBeforeUnmount(() => {
  request += 1
  if (onThemeChange) window.removeEventListener('themechange', onThemeChange)
  onThemeChange = null
})
</script>

<template>
  <figure class="mermaid-figure">
    <div v-if="svg" class="mermaid-canvas" role="img" aria-label="流程图" v-html="svg"></div>
    <p v-else-if="error" class="mermaid-error" role="alert">{{ error }}</p>
    <details class="mermaid-source">
      <summary>查看图表源码</summary>
      <pre>{{ code }}</pre>
    </details>
  </figure>
</template>

<style scoped>
.mermaid-figure {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin: 0.75em 0;
  padding: var(--space-4);
  overflow-x: auto;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.mermaid-canvas {
  display: flex;
  min-width: 0;
  justify-content: center;
}

.mermaid-canvas :deep(svg) {
  max-width: 100%;
  height: auto;
}

/** Mermaid 会写内联色；这里把容器内的通用节点、线和标签统一到设计令牌 */
.mermaid-canvas :deep(.node rect),
.mermaid-canvas :deep(.node polygon),
.mermaid-canvas :deep(.node circle) {
  stroke: var(--color-border-input) !important;
  stroke-width: 1px !important;
}

.mermaid-canvas :deep(.node .label),
.mermaid-canvas :deep(.edgeLabel),
.mermaid-canvas :deep(.cluster-label) {
  color: var(--color-text) !important;
  font-family: var(--font-sans) !important;
}

.mermaid-canvas :deep(.edgePath path),
.mermaid-canvas :deep(.flowchart-link) {
  stroke: var(--color-border-input) !important;
  stroke-width: 1px !important;
}

.mermaid-canvas :deep(.cluster rect) {
  fill: var(--color-bg-subtle) !important;
  stroke: var(--color-border) !important;
}

.mermaid-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-sm);
}

.mermaid-source {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.mermaid-source summary {
  cursor: pointer;
}

.mermaid-source pre {
  max-height: 220px;
  margin: var(--space-2) 0 0;
  padding: var(--space-3);
  overflow: auto;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}
</style>

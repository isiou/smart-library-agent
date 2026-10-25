<script setup>
/**
 * 空间分析图表容器。
 *
 * ECharts 在组件挂载时才动态导入；空间页首屏只加载统计数字，图表按需进入。
 * 主题色与文字色从 style.css 的 CSS 变量读取，避免暗色主题下坐标轴不可读。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  option: { type: Object, required: true },
  height: { type: String, default: '260px' },
  label: { type: String, default: '' },
})

const el = ref(null)
const error = ref('')
let chart = null
let observer = null
let echartsModule = null
let themeQuery = null
let onThemeChange = null

function readTheme() {
  const style = getComputedStyle(document.documentElement)
  const read = (name, fallback) => style.getPropertyValue(name).trim() || fallback
  return {
    color: ['#2563eb', '#0d9488', '#d97706', '#7c3aed', '#dc2626', '#64748b'],
    textStyle: { color: read('--color-text', '#1f2937') },
    legend: { textStyle: { color: read('--color-text-muted', '#64748b') } },
    categoryAxis: {
      axisLabel: { color: read('--color-text-muted', '#64748b') },
      axisLine: { lineStyle: { color: read('--color-border', '#e2e8f0') } },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLabel: { color: read('--color-text-muted', '#64748b') },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: read('--color-border', '#e2e8f0') } },
    },
  }
}

function render() {
  if (!chart) return
  chart.setOption(props.option, true)
}

onMounted(async () => {
  await nextTick()
  try {
    echartsModule = await import('../../utils/echarts')
    chart = echartsModule.default.init(el.value, readTheme())
    render()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => chart?.resize())
      observer.observe(el.value)
    }
  } catch {
    error.value = '图表加载失败，请刷新页面重试'
  }
  // 主题只在 init 时读取一次：系统切换深浅色后图表不会自己跟随，
  // 这里监听变化并按新主题重建实例，否则暗色页面上会留着一套亮色坐标轴。
  if (typeof window !== 'undefined' && window.matchMedia && echartsModule) {
    themeQuery = window.matchMedia('(prefers-color-scheme: dark)')
    onThemeChange = () => {
      if (!el.value) return
      chart?.dispose()
      chart = echartsModule.default.init(el.value, readTheme())
      render()
      chart.resize()
    }
    if (typeof themeQuery.addEventListener === 'function') {
      themeQuery.addEventListener('change', onThemeChange)
    } else if (typeof themeQuery.addListener === 'function') {
      themeQuery.addListener(onThemeChange)
    }
  }
})

watch(() => props.option, render)

onBeforeUnmount(() => {
  if (themeQuery && onThemeChange) {
    if (typeof themeQuery.removeEventListener === 'function') {
      themeQuery.removeEventListener('change', onThemeChange)
    } else if (typeof themeQuery.removeListener === 'function') {
      themeQuery.removeListener(onThemeChange)
    }
  }
  themeQuery = null
  onThemeChange = null
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="space-chart" :style="{ height }" role="img" :aria-label="label || '空间统计图'"></div>
  <p v-if="error" class="chart-error">{{ error }}</p>
</template>

<style scoped>
.space-chart {
  width: 100%;
  min-width: 0;
}
.chart-error {
  margin: 8px 0 0;
  color: var(--color-error);
  font-size: var(--text-xs);
}
</style>

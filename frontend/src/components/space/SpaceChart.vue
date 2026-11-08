<script setup>
/**
 * 空间分析图表容器。
 *
 * ECharts 在组件挂载时才动态导入；空间页首屏只加载统计数字，图表按需进入。
 * 主题色与文字色从 style.css 的 CSS 变量读取，避免暗色主题下坐标轴不可读。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { readChartPalette } from '../../utils/chartTheme'
import { prefersReducedMotion } from '../../utils/motion'

const props = defineProps({
  option: { type: Object, required: true },
  height: { type: String, default: '260px' },
  label: { type: String, default: '' },
})

function formatValue(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number.toLocaleString() : String(value ?? '')
}

/**
 * 图表的读屏替代：把 ECharts option 里的分类与数值摊平成表格。
 * 画布本身对读屏只是一张图，没有这张表就只能听到标题。
 */
const chartTable = computed(() => {
  const option = props.option || {}
  const series = Array.isArray(option.series) ? option.series : []
  const pie = series.find((item) => item?.type === 'pie')
  if (pie) {
    const rows = (pie.data || []).map((item) => [item.name, formatValue(item.value)])
    return rows.length ? { headers: ['分类', '数值'], rows } : null
  }
  const xAxis = Array.isArray(option.xAxis) ? option.xAxis[0] : option.xAxis
  const yAxis = Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis
  const categoryAxis = xAxis?.data?.length ? xAxis : yAxis
  const categories = categoryAxis?.data || []
  const valueSeries = series.filter((item) => Array.isArray(item?.data))
  if (!categories.length || !valueSeries.length) return null
  return {
    headers: ['分类', ...valueSeries.map((item, index) => item.name || `数值${index + 1}`)],
    rows: categories.map((label, index) => [
      label,
      ...valueSeries.map((item) => {
        const value = item.data[index]
        return formatValue(value && typeof value === 'object' ? value.value : value)
      }),
    ]),
  }
})

const el = ref(null)
const error = ref('')
let chart = null
let observer = null
let echartsModule = null
let onThemeChange = null
let disposed = false

function readTheme() {
  const palette = readChartPalette()
  return {
    color: palette.colors,
    textStyle: { color: palette.text },
    legend: { textStyle: { color: palette.muted } },
    categoryAxis: {
      axisLabel: { color: palette.muted },
      axisLine: { lineStyle: { color: palette.border } },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLabel: { color: palette.muted },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: palette.border } },
    },
  }
}

function render() {
  if (!chart) return
  // reduced 时关掉 ECharts 的插值动画（装饰性），数据与坐标轴照常渲染；
  // 非 reduced 时原样传 option，不覆盖视图自己设置的动画配置。
  const option = prefersReducedMotion() ? { ...props.option, animation: false } : props.option
  chart.setOption(option, true)
}

onMounted(async () => {
  await nextTick()
  try {
    echartsModule = await import('../../utils/echarts')
    if (disposed || !el.value) return
    chart = echartsModule.default.init(el.value, readTheme())
    render()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => chart?.resize())
      observer.observe(el.value)
    }
  } catch {
    error.value = '图表加载失败，请刷新页面重试'
  }
  // 主题只在 init 时读取一次：切换深浅色后图表不会自己跟随，
  // 这里监听主题变化并按新主题重建实例，否则暗色页面上会留着一套亮色坐标轴。
  // 监听的是 `themechange` 而不是 `prefers-color-scheme` —— 手动选浅/深色时
  // 系统媒体查询不会变化，图表会停在旧配色上（见 composables/useThemeMode.js）。
  if (typeof window !== 'undefined' && echartsModule) {
    onThemeChange = () => {
      if (!el.value) return
      chart?.dispose()
      chart = echartsModule.default.init(el.value, readTheme())
      render()
      chart.resize()
    }
    window.addEventListener('themechange', onThemeChange)
  }
})

watch(() => props.option, render)

onBeforeUnmount(() => {
  disposed = true
  if (onThemeChange) window.removeEventListener('themechange', onThemeChange)
  onThemeChange = null
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="space-chart" :style="{ height }" role="img" :aria-label="label || '空间统计图'"></div>
  <table v-if="chartTable" class="sr-only">
    <caption>
      {{
        label || '空间统计图'
      }}数据表
    </caption>
    <thead>
      <tr>
        <th v-for="(header, index) in chartTable.headers" :key="index" scope="col">
          {{ header }}
        </th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="(row, index) in chartTable.rows" :key="index">
        <td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td>
      </tr>
    </tbody>
  </table>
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

<script setup>
/** 兴趣图谱分析：主题热度、院系 × 主题热力图与可筛选的读者与主题关系图 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CHART_COLORS, COMMUNITY_GRAPH_COLORS, readChartPalette } from '../../utils/chartTheme'
import { motionDuration, prefersReducedMotion } from '../../utils/motion'

const props = defineProps({
  graph: { type: Object, required: true },
})

const THEME_LIMIT = 12
const HEAT_THEME_LIMIT = 10
const HEAT_DEPT_LIMIT = 8

// 社群配色取自共享色板（见 utils/chartTheme.js）：同一套暖色， 不在本组件里另立一份蓝紫 slate
const COMMUNITY_COLORS = CHART_COLORS

const showPeers = ref(false)
const communityFilter = ref('')
const themeLimit = ref(THEME_LIMIT)
const themeEl = ref(null)
const heatEl = ref(null)
const graphEl = ref(null)
const chartError = ref('')

let echartsLib = null
let themeChart = null
let heatChart = null
let networkChart = null
let resizeObserver = null

const readers = computed(() => (props.graph.nodes || []).filter((node) => node.kind === 'reader'))
const themes = computed(() => (props.graph.nodes || []).filter((node) => node.kind === 'theme'))
const edges = computed(() => props.graph.edges || [])
const interestEdges = computed(() => edges.value.filter((edge) => edge.kind === 'interest'))
const peerEdges = computed(() => edges.value.filter((edge) => edge.kind === 'peer'))
const communities = computed(() => props.graph.communities || [])

const communityNames = computed(() => {
  const names = new Set()
  for (const reader of readers.value) if (reader.community) names.add(reader.community)
  return [...names].sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'))
})

const readerCategories = computed(() => {
  const names = [...communityNames.value]
  if (readers.value.some((reader) => !reader.community)) names.push('未聚类')
  return names
})

const membersByTheme = computed(() => {
  const map = new Map()
  for (const community of communities.value) {
    map.set(community.theme, new Set(community.members.map((member) => `u${member.user_id}`)))
  }
  return map
})

const filterOptions = computed(() => {
  const options = communities.value
    .map((community) => ({
      value: community.theme,
      label: `${community.name}（${community.member_count}）`,
    }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hans-CN'))
  const unclustered = readers.value.filter((reader) => !reader.community)
  if (unclustered.length) {
    options.push({ value: '__unclustered__', label: `未聚类（${unclustered.length}）` })
  }
  return options
})

const categoryIndex = computed(() => {
  const index = new Map([['兴趣主题', 0]])
  readerCategories.value.forEach((name, i) => index.set(name, i + 1))
  return index
})

const categories = computed(() => [
  { name: '兴趣主题', itemStyle: { color: COMMUNITY_GRAPH_COLORS.theme } },
  ...readerCategories.value.map((name, i) => ({
    name,
    itemStyle: {
      color:
        name === '未聚类'
          ? COMMUNITY_GRAPH_COLORS.neutral
          : COMMUNITY_COLORS[communityNames.value.indexOf(name) % COMMUNITY_COLORS.length],
    },
  })),
])

const departmentCount = computed(
  () => new Set(readers.value.map((reader) => reader.department || '未填写院系')).size,
)

/** 主题Size信息 */
function byThemeSize(a, b) {
  return (b.size || 0) - (a.size || 0) || a.label.localeCompare(b.label, 'zh-Hans-CN')
}

const topThemes = computed(() => [...themes.value].sort(byThemeSize).slice(0, THEME_LIMIT))
const labelledThemeIds = computed(() => new Set(topThemes.value.map((theme) => theme.id)))
const displayedThemes = computed(() => [...themes.value].sort(byThemeSize).slice(0, themeLimit.value))
const displayedThemeIds = computed(() => new Set(displayedThemes.value.map((theme) => theme.id)))
const heatThemes = computed(() => [...themes.value].sort(byThemeSize).slice(0, HEAT_THEME_LIMIT))
const departmentRows = computed(() => {
  const counts = new Map()
  for (const reader of readers.value) {
    const department = reader.department || '未填写院系'
    counts.set(department, (counts.get(department) || 0) + 1)
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-Hans-CN'))
    .slice(0, HEAT_DEPT_LIMIT)
    .map(([name]) => name)
})

const heatData = computed(() => {
  const themeIndex = new Map(heatThemes.value.map((theme, i) => [theme.id, i]))
  const departmentIndex = new Map(departmentRows.value.map((name, i) => [name, i]))
  const readerById = new Map(readers.value.map((reader) => [reader.id, reader]))
  const counts = new Map()
  for (const edge of interestEdges.value) {
    const theme = themeIndex.get(edge.target)
    const reader = readerById.get(edge.source)
    if (theme === undefined || !reader) continue
    const department = departmentIndex.get(reader.department || '未填写院系')
    if (department === undefined) continue
    const key = `${department}:${theme}`
    counts.set(key, (counts.get(key) || 0) + 1)
  }
  const data = [...counts.entries()].map(([key, count]) => {
    const [department, theme] = key.split(':').map(Number)
    return [theme, department, count]
  })
  return { data, max: Math.max(1, ...data.map((row) => row[2])) }
})

const filteredNetwork = computed(() => {
  const selected = communityFilter.value
  let visibleReaders = readers.value
  if (selected === '__unclustered__') {
    visibleReaders = readers.value.filter((reader) => !reader.community)
  } else if (selected) {
    const memberIds = membersByTheme.value.get(selected) || new Set()
    visibleReaders = readers.value.filter((reader) => memberIds.has(reader.id))
  }
  const readerIds = new Set(visibleReaders.map((reader) => reader.id))
  const visibleInterest = interestEdges.value.filter(
    (edge) => readerIds.has(edge.source) && displayedThemeIds.value.has(edge.target),
  )
  const themeIds = new Set(visibleInterest.map((edge) => edge.target))
  return {
    readers: visibleReaders,
    themes: displayedThemes.value.filter((theme) => themeIds.has(theme.id)),
    interest: visibleInterest,
    peer: showPeers.value
      ? peerEdges.value.filter((edge) => readerIds.has(edge.source) && readerIds.has(edge.target))
      : [],
  }
})

// 画布对键盘与读屏只是一张图；这里把当前筛选下的节点与关系摊平成可折叠清单
const graphDirectory = computed(() => {
  const labelById = new Map(
    [...readers.value, ...themes.value].map((node) => [node.id, node.label || node.name || node.id]),
  )
  const themeCounts = new Map()
  for (const edge of filteredNetwork.value.interest) {
    themeCounts.set(edge.target, (themeCounts.get(edge.target) || 0) + 1)
  }
  return {
    themes: filteredNetwork.value.themes.map((theme) => ({
      label: theme.label || theme.name || theme.id,
      count: themeCounts.get(theme.id) || 0,
    })),
    readers: filteredNetwork.value.readers.map((reader) => ({
      label: reader.label || reader.name || reader.id,
      meta: [reader.department, reader.community].filter(Boolean).join(' · '),
    })),
    peers: filteredNetwork.value.peer.map((edge) => ({
      source: labelById.get(edge.source) || edge.source,
      target: labelById.get(edge.target) || edge.target,
      similarity: Math.round((edge.weight || 0) * 100),
    })),
  }
})

/** escapeHtml信息 */
function escapeHtml(value) {
  return String(value ?? '').replace(
    /[&<>"']/g,
    (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char],
  )
}

/** 读取Palette信息 */
function readPalette() {
  return readChartPalette()
}

/** tooltipBase信息 */
function tooltipBase(palette) {
  return {
    backgroundColor: palette.surface,
    borderColor: palette.border,
    textStyle: { color: palette.text, fontSize: 12 },
    extraCssText: 'border-radius: 8px; box-shadow: 0 12px 32px rgb(38 37 30 / 14%);',
  }
}

/** truncate信息 */
function truncate(text, max = 12) {
  const value = String(text || '')
  return value.length > max ? `${value.slice(0, max)}…` : value
}

/**
 * 渲染主题Chart信息
 */
function renderThemeChart() {
  if (!themeChart) return
  const palette = readPalette()
  const rows = topThemes.value
  themeChart.setOption(
    {
      animation: !prefersReducedMotion(),
      animationDuration: motionDuration(350),
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        ...tooltipBase(palette),
        formatter: (params) =>
          `<strong>${escapeHtml(params[0].name)}</strong><br/>${params[0].value} 位读者感兴趣`,
      },
      grid: { left: 8, right: 34, top: 8, bottom: 8, containLabel: true },
      xAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: palette.border } },
        axisLabel: { color: palette.muted, fontSize: 11 },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: rows.map((theme) => theme.label),
        axisTick: { show: false },
        axisLine: { show: false },
        axisLabel: { color: palette.text, width: 110, overflow: 'truncate', fontSize: 11 },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 16,
          data: rows.map((theme) => theme.size || 0),
          itemStyle: { color: palette.accent, borderRadius: [0, 6, 6, 0] },
          label: {
            show: true,
            position: 'right',
            color: palette.muted,
            fontSize: 11,
          },
        },
      ],
    },
    true,
  )
}

/**
 * 渲染HeatChart信息
 */
function renderHeatChart() {
  if (!heatChart) return
  const palette = readPalette()
  const themes = heatThemes.value
  const departments = departmentRows.value
  heatChart.setOption(
    {
      animation: !prefersReducedMotion(),
      animationDuration: motionDuration(350),
      tooltip: {
        position: 'top',
        ...tooltipBase(palette),
        formatter: (params) =>
          `${escapeHtml(departments[params.value[1]])} × ${escapeHtml(themes[params.value[0]].label)}` +
          `<br/>${params.value[2]} 位读者`,
      },
      grid: { left: 8, right: 16, top: 8, bottom: 56, containLabel: true },
      xAxis: {
        type: 'category',
        data: themes.map((theme) => theme.label),
        axisTick: { show: false },
        axisLine: { lineStyle: { color: palette.border } },
        axisLabel: {
          color: palette.muted,
          interval: 0,
          rotate: 30,
          width: 88,
          overflow: 'truncate',
          fontSize: 11,
        },
      },
      yAxis: {
        type: 'category',
        data: departments,
        axisTick: { show: false },
        axisLine: { show: false },
        axisLabel: { color: palette.text, width: 110, overflow: 'truncate', fontSize: 11 },
      },
      visualMap: {
        min: 0,
        max: heatData.value.max,
        calculable: false,
        orient: 'horizontal',
        left: 'center',
        bottom: 0,
        itemWidth: 10,
        itemHeight: 80,
        inRange: {
          color: palette.scale,
        },
        textStyle: { color: palette.muted, fontSize: 10 },
      },
      series: [
        {
          type: 'heatmap',
          data: heatData.value.data,
          label: { show: true, color: palette.text, fontSize: 10 },
          itemStyle: { borderColor: palette.surface, borderWidth: 2 },
          emphasis: {
            itemStyle: { shadowBlur: 8, shadowColor: 'rgba(15, 23, 42, 0.25)' },
          },
        },
      ],
    },
    true,
  )
}

/**
 * networkTooltip信息
 *
 * @param params 参数值
 *
 * @returns 处理结果
 */
function networkTooltip(params) {
  const data = params.data || {}
  if (params.dataType === 'edge') {
    if (data._kind === 'peer') {
      return `同好关系<br/>相似度 ${Math.round((data._weight || 0) * 100)}%`
    }
    return '兴趣关联'
  }
  if (data._kind === 'theme') {
    return `<strong>${escapeHtml(data._label)}</strong><br/>${data.value} 位读者感兴趣`
  }
  const parts = [escapeHtml(data._department || '未填写院系')]
  if (data._community) parts.push(escapeHtml(data._community))
  return `<strong>${escapeHtml(data._label)}</strong><br/>` + `${parts.join(' · ')}<br/>兴趣 ${data.value} 个`
}

/**
 * 渲染NetworkChart信息
 */
function renderNetworkChart() {
  if (!networkChart) return
  const palette = readPalette()
  const { readers: visibleReaders, themes: visibleThemes, interest, peer } = filteredNetwork.value
  const categoryOf = (reader) => categoryIndex.value.get(reader.community || '未聚类') || 0
  const nodes = [
    ...visibleThemes.map((theme) => ({
      name: theme.id,
      _label: theme.label,
      _kind: 'theme',
      value: theme.size || 0,
      symbol: 'diamond',
      symbolSize: Math.min(30, 13 + (theme.size || 0) * 1.4),
      category: 0,
      // 24 个主题标签在窄屏必然互相压住或伸出画布；只常驻前 12 个， 其余靠悬停显示，与上方主题热度榜保持一致
      label: { show: labelledThemeIds.value.has(theme.id) },
    })),
    ...visibleReaders.map((reader) => ({
      name: reader.id,
      _label: reader.label,
      _kind: 'reader',
      _department: reader.department,
      _community: reader.community,
      value: reader.size || 0,
      symbolSize: 10,
      category: categoryOf(reader),
      label: { show: false },
    })),
  ]
  const links = [
    ...interest.map((edge) => ({
      source: edge.source,
      target: edge.target,
      _kind: 'interest',
      lineStyle: { color: COMMUNITY_GRAPH_COLORS.neutral, width: 0.8, opacity: 0.28 },
    })),
    ...peer.map((edge) => ({
      source: edge.source,
      target: edge.target,
      _kind: 'peer',
      _weight: edge.weight,
      lineStyle: {
        color: COMMUNITY_GRAPH_COLORS.peer,
        width: 1 + Math.max(0, (edge.weight || 0.6) - 0.6) * 4,
        opacity: 0.38,
        curveness: 0.12,
      },
    })),
  ]
  networkChart.setOption(
    {
      animation: !prefersReducedMotion(),
      animationDuration: motionDuration(300),
      tooltip: {
        confine: true,
        ...tooltipBase(palette),
        formatter: networkTooltip,
      },
      legend: [
        {
          type: 'scroll',
          bottom: 0,
          icon: 'circle',
          itemWidth: 9,
          itemHeight: 9,
          data: categories.value.map((category) => category.name),
          textStyle: { color: palette.muted, fontSize: 11 },
          pageTextStyle: { color: palette.muted },
        },
      ],
      series: [
        {
          type: 'graph',
          layout: 'force',
          roam: true,
          draggable: true,
          data: nodes,
          links,
          categories: categories.value,
          top: 16,
          bottom: 46,
          left: 30,
          right: 34,
          force: {
            repulsion: 520,
            edgeLength: [70, 160],
            gravity: 0.08,
            friction: 0.15,
            layoutAnimation: false,
          },
          label: {
            show: false,
            position: 'right',
            distance: 4,
            color: palette.text,
            fontSize: 10,
            formatter: (params) => truncate(params.data?._label || params.name, 10),
          },
          labelLayout: { hideOverlap: true },
          emphasis: {
            focus: 'adjacency',
            label: { show: true },
            lineStyle: { width: 2.2, opacity: 0.9 },
          },
          lineStyle: { color: COMMUNITY_GRAPH_COLORS.neutral, width: 1, opacity: 0.32, curveness: 0.08 },
          itemStyle: { borderColor: palette.surface, borderWidth: 1 },
          scaleLimit: { min: 0.35, max: 5 },
        },
      ],
    },
    true,
  )
}

/** 渲染信息 */
function renderAll() {
  renderThemeChart()
  renderHeatChart()
  renderNetworkChart()
}

/** 重置View信息 */
function resetView() {
  renderNetworkChart()
}

watch(showPeers, renderNetworkChart)
watch(communityFilter, renderNetworkChart)
watch(themeLimit, renderNetworkChart)
watch(
  () => props.graph,
  () => renderAll(),
)

let onThemeChange = null

onMounted(async () => {
  await nextTick()
  try {
    const module = await import('../../utils/echarts')
    echartsLib = module.default
    themeChart = echartsLib.init(themeEl.value)
    heatChart = echartsLib.init(heatEl.value)
    networkChart = echartsLib.init(graphEl.value)
    renderAll()
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => {
        themeChart?.resize()
        heatChart?.resize()
        networkChart?.resize()
      })
      for (const element of [themeEl.value, heatEl.value, graphEl.value]) {
        if (element) resizeObserver.observe(element)
      }
    }
  } catch {
    chartError.value = '图表加载失败，请刷新页面重试。'
  }
  // 配色每次渲染都会重读 CSS 变量，但切换主题不会触发重渲染： 监听 `themechange` 补一次 `renderAll()`，否则暗色页面上会留着亮色图表
  if (typeof window !== 'undefined') {
    onThemeChange = () => renderAll()
    window.addEventListener('themechange', onThemeChange)
  }
})

onBeforeUnmount(() => {
  if (onThemeChange) window.removeEventListener('themechange', onThemeChange)
  onThemeChange = null
  resizeObserver?.disconnect()
  themeChart?.dispose()
  heatChart?.dispose()
  networkChart?.dispose()
})
</script>

<template>
  <div class="interest-analytics">
    <div class="analytics-metrics">
      <div class="metric">
        <strong>{{ readers.length }}</strong>
        <span>读者</span>
      </div>
      <div class="metric">
        <strong>{{ themes.length }}</strong>
        <span>兴趣主题</span>
      </div>
      <div class="metric">
        <strong>{{ communities.length }}</strong>
        <span>研读社群</span>
      </div>
      <div class="metric">
        <strong>{{ departmentCount }}</strong>
        <span>院系</span>
      </div>
      <div class="metric">
        <strong>{{ peerEdges.length }}</strong>
        <span>同好关系</span>
      </div>
    </div>

    <p v-if="chartError" class="chart-error" role="alert">{{ chartError }}</p>

    <div class="chart-grid">
      <article class="chart-card">
        <header class="chart-head">
          <h3>主题热度</h3>
          <p class="muted small">统计兴趣词中出现该主题的读者数</p>
        </header>
        <div ref="themeEl" class="chart theme-chart" role="img" aria-label="兴趣主题分布图"></div>
      </article>

      <article class="chart-card">
        <header class="chart-head">
          <h3>院系 × 主题</h3>
          <p class="muted small">格子颜色越深，表示该院系关注该主题的读者越多</p>
        </header>
        <div ref="heatEl" class="chart heat-chart" role="img" aria-label="院系与主题关注热力图"></div>
      </article>
    </div>

    <article class="chart-card">
      <header class="chart-head graph-head">
        <div>
          <h3>读者与主题关系</h3>
          <p class="muted small">可缩放、拖拽节点，悬停查看详情</p>
        </div>
        <div class="graph-tools">
          <label class="peer-toggle">
            <input v-model="showPeers" type="checkbox" />
            显示同好关系
          </label>
          <select v-model="communityFilter" class="form-select graph-select" aria-label="按社群筛选">
            <option value="">全部社群</option>
            <option v-for="option in filterOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <select
            v-if="themes.length > THEME_LIMIT"
            v-model.number="themeLimit"
            class="form-select graph-select"
            aria-label="主题数量"
          >
            <option :value="THEME_LIMIT">主题 Top {{ THEME_LIMIT }}</option>
            <option :value="themes.length">全部 {{ themes.length }} 个主题</option>
          </select>
          <button type="button" class="btn btn-secondary btn-sm" @click="resetView">重置视图</button>
        </div>
      </header>
      <div ref="graphEl" class="chart network-chart" role="img" aria-label="读者与主题关系图"></div>
      <p v-if="!filteredNetwork.readers.length && !filteredNetwork.themes.length" class="chart-empty">
        当前筛选下没有可展示的读者或主题
      </p>
      <details class="graph-data">
        <summary>查看节点与关系清单</summary>
        <div class="graph-data-grid">
          <section>
            <h4>主题（{{ graphDirectory.themes.length }}）</h4>
            <ul>
              <li v-for="(theme, index) in graphDirectory.themes" :key="index">
                {{ theme.label }}<span class="muted"> · {{ theme.count }} 位读者</span>
              </li>
            </ul>
          </section>
          <section>
            <h4>读者（{{ graphDirectory.readers.length }}）</h4>
            <ul>
              <li v-for="(reader, index) in graphDirectory.readers" :key="index">
                {{ reader.label }}
                <span v-if="reader.meta" class="muted"> · {{ reader.meta }}</span>
              </li>
            </ul>
          </section>
          <section v-if="graphDirectory.peers.length" class="peer-list">
            <h4>同好关系（{{ graphDirectory.peers.length }}）</h4>
            <ul>
              <li v-for="(peer, index) in graphDirectory.peers" :key="index">
                {{ peer.source }} — {{ peer.target }}
                <span class="muted"> · 相似度 {{ peer.similarity }}%</span>
              </li>
            </ul>
          </section>
        </div>
      </details>
    </article>
  </div>
</template>

<style scoped>
.interest-analytics {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.analytics-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: var(--space-3);
}

.metric {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.metric strong {
  font-size: var(--text-xl);
  line-height: 1.1;
}

.metric span {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.chart-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}

.chart-card {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.chart-head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-bottom: var(--space-3);
}

.chart-head h3 {
  margin: 0;
  font-size: var(--text-base);
}

.chart-head p {
  margin: 0;
}

.graph-head {
  flex-direction: row;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.graph-tools {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.peer-toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  white-space: nowrap;
}

.peer-toggle input {
  accent-color: var(--color-primary);
}

.graph-select {
  width: auto;
  min-width: 150px;
}

.chart {
  width: 100%;
}

.theme-chart,
.heat-chart {
  height: 300px;
}

.network-chart {
  height: 560px;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-md);
}

.chart-error {
  margin: var(--space-3) 0 0;
  color: var(--color-error-text);
  font-size: var(--text-sm);
}

.chart-empty {
  padding: var(--space-4);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  text-align: center;
}

.graph-data {
  margin-top: var(--space-3);
  border-top: 1px solid var(--color-border);
  padding-top: var(--space-3);
  font-size: var(--text-sm);
}

.graph-data summary {
  cursor: pointer;
  color: var(--color-text-secondary);
}

.graph-data-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: var(--space-4);
  margin-top: var(--space-3);
}

.graph-data h4 {
  margin: 0 0 var(--space-2);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  color: var(--color-text);
}

.graph-data ul {
  max-height: 240px;
  margin: 0;
  padding-left: 18px;
  overflow-y: auto;
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
}

@media (max-width: 900px) {
  .chart-grid {
    grid-template-columns: 1fr;
  }

  .network-chart {
    height: 460px;
  }
}
</style>

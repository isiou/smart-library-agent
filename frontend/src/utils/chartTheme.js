/** 图表配色（唯一来源） */

export const CHART_COLORS = [
  '#2563eb', // --color-primary 主蓝
  '#16a34a', // --color-success 绿
  '#0d9488', // 青（图表专用，无对应令牌）
  '#a47b45', // --dh-gold 暖金
  '#6745b6', // --color-accent 紫
  '#64748b', // 灰（图表专用）
]

/** 连续色阶（热力图）：浅蓝 → 中蓝 → 主蓝 */
export const CHART_SCALE_LIGHT = ['#eff6ff', '#93c5fd', '#2563eb']
export const CHART_SCALE_DARK = ['#1e3a5f', '#2563eb', '#93c5fd']

/** 亮色令牌兜底值：与 style.css 的 :root 定义一致 */
export const CHART_LIGHT_FALLBACKS = Object.freeze({
  text: '#0f172a',
  muted: '#5b6b7f',
  border: '#e2e8f0',
  surface: '#ffffff',
  accent: '#2563eb',
  accentText: '#2563eb',
})

/** 图谱节点类型色：graphModel.js 的 TYPE_COLORS 从这里派生 */
export const GRAPH_TYPE_COLORS = Object.freeze({
  person: '#c0392b',
  place: '#2e7d32',
  org: '#1565c0',
  work: '#8e44ad',
  event: '#d68910',
  time: '#00838f',
  keyword: '#7c3aed',
  concept: '#6b7280',
})

/** 特藏分类色：与图谱节点色同源，只换业务 key（useSpecialItems.js 使用） */
export const COLLECTION_TYPE_COLORS = Object.freeze({
  minnan: GRAPH_TYPE_COLORS.person,
  hongshu: GRAPH_TYPE_COLORS.place,
  language: GRAPH_TYPE_COLORS.org,
  other: GRAPH_TYPE_COLORS.concept,
})

/** G6 图谱画布读 --dh-* 令牌时的兜底色（无 DOM / 令牌尚未就绪） */
export const DH_GRAPH_THEME = Object.freeze({
  label: '#1f2937',
  muted: '#6b6153',
  surface: '#ffffff',
  line: '#d8cbb4',
  accent: '#9b2c22',
})

/** 社群关系图的固定语义色（DH 暖纸子主题，不随明暗切换） */
export const COMMUNITY_GRAPH_COLORS = Object.freeze({
  theme: '#9b2c22', // 兴趣主题节点：DH 强调红
  neutral: '#a8a49a', // 未聚类 / 兴趣连线：中性灰（--dh-scene-tooltip）
  peer: CHART_COLORS[3], // 同好连线：暖金，与色板第 4 档同源
})

/** 三维馆藏场景（LayoutScene.vue）的固定配色：深底剖切模型，明暗同值 */
export const LAYOUT_SCENE_COLORS = Object.freeze({
  bg: 0x17181a,
  edge: 0x2b2c2e,
  slab: 0xf4f2ec,
  slabDim: 0xd9d7d0,
  neutral: 0x8f8b81,
  openFill: 0xc4cfda,
  openEdge: 0x7f8a96,
  hoverFill: 0xffe6a3,
  hoverEdge: 0xffd166,
  light: 0xffffff,
  hemiGround: 0x2a2a28,
  emissiveOff: 0x000000,
  amenity: Object.freeze({
    reading: 0xd9a441,
    service: 0x2f6b9c,
    exhibition: 0x1a7a59,
  }),
})

/** 读取当前主题下的图表配色 */
export function readChartPalette() {
  const style = getComputedStyle(document.documentElement)
  const read = (name, fallback) => style.getPropertyValue(name).trim() || fallback
  const dark = document.documentElement.dataset.theme === 'dark'
  return {
    dark,
    colors: CHART_COLORS,
    text: read('--color-text', CHART_LIGHT_FALLBACKS.text),
    muted: read('--color-text-muted', CHART_LIGHT_FALLBACKS.muted),
    border: read('--color-border', CHART_LIGHT_FALLBACKS.border),
    surface: read('--color-surface', CHART_LIGHT_FALLBACKS.surface),
    accent: read('--color-primary', CHART_LIGHT_FALLBACKS.accent),
    accentText: read('--color-primary-text', CHART_LIGHT_FALLBACKS.accentText),
    scale: dark ? CHART_SCALE_DARK : CHART_SCALE_LIGHT,
  }
}

/** 同步 / 索引状态图的语义色：与 style.css 的语义色同源 */
export const CHART_STATUS_COLORS = Object.freeze({
  success: CHART_COLORS[1], // --color-success
  partial: '#d97706', // --color-warning
  failed: '#dc2626', // --color-error
  running: CHART_COLORS[0], // --color-primary
  warning: '#d97706',
  onPrimary: '#ffffff', // 柱内标签白字
})

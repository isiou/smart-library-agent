/**
 * 图表配色（唯一来源）。
 *
 * ECharts 与 G6 只接受具体颜色值，读不了 CSS 变量的名字，所以色板必须落成字面值。
 * 落成字面值就会漂移 —— 三张图各写一份，改主题时必然漏掉一两张。这里集中一份，
 * 并在注释里标明它对应 style.css 的哪个令牌；新增图表一律从这里取色。
 *
 * 色板以主蓝打头，后面五档沿用绿 / 青 / 金 / 紫 / 灰：
 * 图表要的是系列之间两两可辨，全刷成蓝反而分不清，所以只把第一序列对齐品牌色。
 */

export const CHART_COLORS = [
  '#2563eb', // --color-primary 主蓝
  '#16a34a', // --color-success 绿
  '#0d9488', // 青（图表专用，无对应令牌）
  '#a47b45', // --dh-gold 暖金
  '#6745b6', // --color-accent 紫
  '#64748b', // 灰（图表专用）
]

/** 连续色阶（热力图）：浅蓝 → 中蓝 → 主蓝。暗色下反转为深蓝底 → 亮蓝。 */
export const CHART_SCALE_LIGHT = ['#eff6ff', '#93c5fd', '#2563eb']
export const CHART_SCALE_DARK = ['#1e3a5f', '#2563eb', '#93c5fd']

/**
 * 亮色令牌兜底值：与 style.css 的 :root 定义一致。
 * readChartPalette() 的六个 fallback 以前是散落的字面值（第 3 份拷贝），
 * 现在统一从这一份派生，避免改主题时漏改；readChartPalette() 的返回值不变。
 */
export const CHART_LIGHT_FALLBACKS = Object.freeze({
  text: '#0f172a',
  muted: '#5b6b7f',
  border: '#e2e8f0',
  surface: '#ffffff',
  accent: '#2563eb',
  accentText: '#2563eb',
})

/** 图谱节点类型色：graphModel.js 的 TYPE_COLORS 从这里派生。 */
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

/** 特藏分类色：与图谱节点色同源，只换业务 key（useSpecialItems.js 使用）。 */
export const COLLECTION_TYPE_COLORS = Object.freeze({
  minnan: GRAPH_TYPE_COLORS.person,
  hongshu: GRAPH_TYPE_COLORS.place,
  language: GRAPH_TYPE_COLORS.org,
  other: GRAPH_TYPE_COLORS.concept,
})

/** G6 图谱画布读 --dh-* 令牌时的兜底色（无 DOM / 令牌尚未就绪）。 */
export const DH_GRAPH_THEME = Object.freeze({
  label: '#1f2937',
  muted: '#6b6153',
  surface: '#ffffff',
  line: '#d8cbb4',
  accent: '#9b2c22',
})

/** 社群关系图的固定语义色（DH 暖纸子主题，不随明暗切换）。 */
export const COMMUNITY_GRAPH_COLORS = Object.freeze({
  theme: '#9b2c22', // 兴趣主题节点：DH 强调红
  neutral: '#a8a49a', // 未聚类 / 兴趣连线：中性灰（--dh-scene-tooltip）
  peer: CHART_COLORS[3], // 同好连线：暖金，与色板第 4 档同源
})

/** 三维馆藏场景（LayoutScene.vue）的固定配色：深底剖切模型，明暗同值。 */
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

/**
 * 读取当前主题下的图表配色。颜色从 CSS 变量读，主题切换后重新调用即可。
 * 变量缺失时退回与 style.css 一致的亮色值，避免图表在令牌尚未就绪时变成黑色。
 *
 * 明暗判定读的是 `<html data-theme>` 而不是 `prefers-color-scheme`：
 * 手动选择浅/深色时必须压过系统设置（见 composables/useThemeMode.js）。
 */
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

/**
 * 同步 / 索引状态图的语义色：与 style.css 的语义色同源。
 * 之前 AdminSyncView 与 AdminDashboardView 各写一份十六进制，调色必然漏掉一处；
 * 这里集中登记，ECharts 仍然是字面值，但只有这一份。
 */
export const CHART_STATUS_COLORS = Object.freeze({
  success: CHART_COLORS[1], // --color-success
  partial: '#d97706', // --color-warning
  failed: '#dc2626', // --color-error
  running: CHART_COLORS[0], // --color-primary
  warning: '#d97706',
  onPrimary: '#ffffff', // 柱内标签白字
})

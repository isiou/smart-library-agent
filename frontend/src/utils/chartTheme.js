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
    text: read('--color-text', '#0f172a'),
    muted: read('--color-text-muted', '#5b6b7f'),
    border: read('--color-border', '#e2e8f0'),
    surface: read('--color-surface', '#ffffff'),
    accent: read('--color-primary', '#2563eb'),
    accentText: read('--color-primary-text', '#2563eb'),
    scale: dark ? CHART_SCALE_DARK : CHART_SCALE_LIGHT,
  }
}

/**
 * 把 style.css 的设计令牌翻译成 Naive UI 的主题。
 *
 * 单一事实源仍是 style.css：亮暗两套 `--color-*` 令牌在那里定义，这里只在
 * 主题切换时读取一份计算值交给 `NConfigProvider` —— Naive 组件永远跟着
 * 令牌走，不会出现「库一套蓝、页面一套蓝」。
 *
 * 明暗的判定来自 `useThemeMode` 的 `resolved`（跟随系统 / 浅色 / 深色三档解析后的结果），
 * 不再自己读 `prefers-color-scheme`：手动选择必须能压过系统设置。
 */
import { computed } from 'vue'
import { darkTheme } from 'naive-ui'
import { useThemeMode } from './useThemeMode'

/** Naive 主题键 → style.css 令牌。只映射基础色：悬停/按压态由 Naive 自行派生。 */
const TOKEN_MAP = {
  // Naive 用 primaryColor 同时承担实心按钮底色与小字强调，所以取「实心填充」那一档
  // （白字压在上面够 4.5:1）。CTA 与主色同为亮蓝，不需要给它单独建主题键。
  primaryColor: '--color-primary-strong',
  primaryColorSuppl: '--color-primary-strong',
  primaryColorHover: '--color-primary-strong-hover',
  primaryColorPressed: '--color-primary-active',
  infoColor: '--color-info',
  successColor: '--color-success',
  warningColor: '--color-warning',
  errorColor: '--color-error',
  bodyColor: '--color-bg',
  cardColor: '--color-surface',
  modalColor: '--color-surface',
  popoverColor: '--color-surface',
  hoverColor: '--color-surface-hover',
  borderColor: '--color-border',
  dividerColor: '--color-border-light',
  textColorBase: '--color-text',
  textColor1: '--color-text',
  textColor2: '--color-text-secondary',
  textColor3: '--color-text-muted',
  fontFamily: '--font-sans',
}

/** Naive UI 的主题与令牌覆盖；跟随 `useThemeMode` 的明暗结果。 */
export function useNaiveTheme() {
  const { resolved } = useThemeMode()

  /** darkTheme | null：null 表示沿用 Naive 的亮色默认，再由 overrides 覆盖。 */
  const theme = computed(() => (resolved.value === 'dark' ? darkTheme : null))

  const overrides = computed(() => {
    // 先读一次 resolved 建立依赖：主题一变，下面的令牌就得重新从计算样式里取，
    // 否则 Naive 的表格与弹窗会停在上一套配色。
    resolved.value
    if (typeof document === 'undefined') return {}
    const style = getComputedStyle(document.documentElement)
    const read = (name) => style.getPropertyValue(name).trim()
    const common = {}
    for (const [key, token] of Object.entries(TOKEN_MAP)) {
      const value = style.getPropertyValue(token).trim()
      if (value) common[key] = value
    }
    // 圆角取 md（8px）：与 CTA 按钮、输入框同一档。规范里 6px 只给紧凑行用。
    const radius = style.getPropertyValue('--radius-md').trim()
    if (radius) {
      common.borderRadius = radius
      common.borderRadiusSmall = radius
    }
    // 表格行距与表头底色：size=small 的默认行距偏紧，管理端表格放宽一档；
    // 表头用页面底色垫出一层，与旧手写表格的视觉层级一致。
    const thColor = read('--color-bg')
    const thTextColor = read('--color-text-muted')
    const thPadding = '10px 14px'
    const tdPadding = '12px 14px'
    return {
      common,
      DataTable: {
        ...(thColor ? { thColor } : {}),
        ...(thTextColor ? { thTextColor } : {}),
        thPaddingSmall: thPadding,
        tdPaddingSmall: tdPadding,
        thPaddingMedium: thPadding,
        tdPaddingMedium: tdPadding,
      },
    }
  })

  return { theme, overrides }
}

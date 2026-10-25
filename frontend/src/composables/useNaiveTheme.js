/**
 * 把 style.css 的设计令牌翻译成 Naive UI 的主题。
 *
 * 单一事实源仍是 style.css：亮暗两套 `--color-*` 令牌在那里定义，这里只在
 * 主题切换时读取一份计算值交给 `NConfigProvider` —— Naive 组件永远跟着
 * 令牌走，不会出现「库一套蓝、页面一套蓝」。切换深浅色由
 * `prefers-color-scheme` 驱动（与 style.css 同一机制），切换后重读令牌。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { darkTheme } from 'naive-ui'

/** Naive 主题键 → style.css 令牌。只映射基础色：悬停/按压态由 Naive 自行派生。 */
const TOKEN_MAP = {
  primaryColor: '--color-primary',
  primaryColorSuppl: '--color-primary',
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

export function useNaiveTheme() {
  const darkQuery =
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia('(prefers-color-scheme: dark)')
      : null
  const isDark = ref(darkQuery?.matches ?? false)
  // 切换主题时令牌的计算值才会变化，用这个计数建立 computed 的重算依赖
  const schemeTick = ref(0)

  function onSchemeChange() {
    isDark.value = darkQuery?.matches ?? false
    schemeTick.value += 1
  }

  onMounted(() => darkQuery?.addEventListener('change', onSchemeChange))
  onBeforeUnmount(() => darkQuery?.removeEventListener('change', onSchemeChange))

  /** darkTheme | null：null 表示沿用 Naive 的亮色默认，再由 overrides 覆盖。 */
  const theme = computed(() => (isDark.value ? darkTheme : null))

  const overrides = computed(() => {
    schemeTick.value
    if (typeof document === 'undefined') return {}
    const style = getComputedStyle(document.documentElement)
    const read = (name) => style.getPropertyValue(name).trim()
    const common = {}
    for (const [key, token] of Object.entries(TOKEN_MAP)) {
      const value = style.getPropertyValue(token).trim()
      if (value) common[key] = value
    }
    const radius = style.getPropertyValue('--radius-sm').trim()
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

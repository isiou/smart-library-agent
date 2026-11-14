/**
 * 主题模式：跟随系统 / 浅色 / 深色。
 *
 * 单一事实源是 `<html data-theme="light|dark">` —— style.css 只认这个属性，
 * 不再直接读 `prefers-color-scheme`。原因很直接：手动选择必须能压过系统设置，
 * 而媒体查询做不到"用户选了浅色但系统是深色"这件事。`system` 这一档由本模块
 * 解析成具体值再写进属性，系统切换时重新解析。
 *
 * 首帧之前由 index.html 里的内联脚本先写一次属性（否则会先闪一帧亮色再变暗）；
 * 本模块启动后接管，并负责跨标签页同步。
 */
import { computed, ref } from 'vue'

const STORAGE_KEY = 'ai-library-theme'
const DARK_QUERY = '(prefers-color-scheme: dark)'

/** 三档的展示名。顺序即菜单顺序：先"跟随系统"，再两个明确选项。 */
export const THEME_MODE_OPTIONS = [
  { value: 'system', label: '跟随系统', icon: 'monitor' },
  { value: 'light', label: '浅色', icon: 'sun' },
  { value: 'dark', label: '深色', icon: 'moon' },
]

const MODES = THEME_MODE_OPTIONS.map((item) => item.value)
const THEME_TRANSITION_CLASS = 'theme-transition'
/** 略长于 --duration-normal(200ms)：过渡结束后再摘掉临时 class。 */
const THEME_TRANSITION_MS = 240
let themeTransitionTimer = null

function readStoredMode() {
  if (typeof window === 'undefined') return 'system'
  try {
    const value = window.localStorage.getItem(STORAGE_KEY)
    return MODES.includes(value) ? value : 'system'
  } catch {
    // 隐私模式下 localStorage 会抛异常；退回跟随系统，不影响页面可用性。
    return 'system'
  }
}

const mode = ref(readStoredMode())
// 模块加载时就取一次系统偏好：等到 onMounted 才填，首帧的 `resolved` 会是亮的，
// Naive 的表格与弹窗会先用一套亮色主题渲染一次。
const systemDark = ref(
  typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(DARK_QUERY).matches : false,
)

/** 实际生效的主题：`system` 解析成系统当前值，其余原样。 */
const resolved = computed(() =>
  mode.value === 'system' ? (systemDark.value ? 'dark' : 'light') : mode.value,
)

function apply() {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  const value = resolved.value
  const changing = root.dataset.theme && root.dataset.theme !== value
  const reducedMotion =
    typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (changing && !reducedMotion) {
    // 先挂过渡 class，再改 data-theme；摘除由定时器负责，连续切换会顺延。
    root.classList.add(THEME_TRANSITION_CLASS)
    window.clearTimeout(themeTransitionTimer)
    themeTransitionTimer = window.setTimeout(() => {
      root.classList.remove(THEME_TRANSITION_CLASS)
      themeTransitionTimer = null
    }, THEME_TRANSITION_MS)
  }
  root.dataset.theme = value
  root.style.colorScheme = value
  // 移动端地址栏等浏览器 UI 跟着走；写死 media 查询的话手动切换不会生效。
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', value === 'dark' ? '#0f172a' : '#2563eb')
  // ECharts / G6 读不了 CSS 变量，靠这个事件重新取色（见 utils/chartTheme.js）。
  window.dispatchEvent(new Event('themechange'))
}

/** 设置模式并落盘。传入非法值时忽略，避免手写 localStorage 把界面卡成无主题。 */
export function setThemeMode(next) {
  if (!MODES.includes(next) || next === mode.value) return
  mode.value = next
  try {
    window.localStorage.setItem(STORAGE_KEY, next)
  } catch {
    // 存不下就只在本次会话生效，不阻断切换。
  }
  apply()
}

let started = false
let mediaQuery = null

function onSystemChange(event) {
  systemDark.value = event.matches
  // 只有"跟随系统"这一档需要跟着系统变；明确选了浅/深色时不该被系统覆盖。
  if (mode.value === 'system') apply()
}

function onStorage(event) {
  if (event.key !== STORAGE_KEY) return
  const next = MODES.includes(event.newValue) ? event.newValue : 'system'
  if (next === mode.value) return
  mode.value = next
  apply()
}

/** 应用启动时调用一次（App.vue 的 onMounted）。重复调用无副作用。 */
export function startThemeSync() {
  if (started || typeof window === 'undefined') return
  started = true
  mediaQuery = window.matchMedia(DARK_QUERY)
  systemDark.value = mediaQuery.matches
  mediaQuery.addEventListener('change', onSystemChange)
  window.addEventListener('storage', onStorage)
  apply()
}

/** 当前主题模式、解析后的明暗值、三档选项与切换方法。 */
export function useThemeMode() {
  return {
    mode,
    resolved,
    options: THEME_MODE_OPTIONS,
    setMode: setThemeMode,
  }
}

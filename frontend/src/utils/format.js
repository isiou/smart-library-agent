/**
 * 展示层的日期与数字格式化。
 *
 * 空值哨兵
 *
 * 统一用 `—`（U+2014）。哨兵是文案不是逻辑，所以 `formatDate` 留了 `options.empty`
 * 让调用方传自己的说法（「日期未注明 / 时间待定 / 尚未同步」），默认仍是 `—`。
 * 空值要么走哨兵、要么由外层 `v-if` 决定不渲染，同一个位置不要两种写法混用。
 *
 * 为什么默认输出 `YYYY-MM-DD` 而不是 `toLocaleDateString()`
 *
 * `iso.slice(0, 10)` 这种朴素切法与响应字段逐字一致、可排序，所以默认走它。
 * 本地化格式（`2026/3/5`、`2026年3月5日`）确有两处需要，用 `{ style: 'locale' }` /
 * `{ style: 'long' }` 显式选择 ——
 * 默认值只保留一种，避免同一个日期在列表与详情里长得不一样。
 *
 * 输入约定：后端返回 ISO 8601 字符串（`2026-03-05T14:30:00`）。
 */

const EMPTY = '—'
const ISO_DATE = /^\d{4}-\d{2}-\d{2}/
const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/
const ISO_MINUTE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/
const AWARE_SUFFIX = /(?:Z|[+-]\d{2}:?\d{2})$/

/** 条形图最小可见宽度（%）：计数为 0 也画这么宽，否则「有记录但看不见」。 */
const MIN_BAR_PERCENT = 1.5

function textOf(value) {
  if (value === null || value === undefined) return ''
  return String(value).trim()
}

function toDate(value) {
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

function pad2(value) {
  return String(value).padStart(2, '0')
}

/** 浏览器本地时区的 YYYY-MM-DD，用于带时区的时间（UTC / +08:00）。 */
function localDateString(date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`
}

function localDateTimeString(date) {
  return `${localDateString(date)} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}

/**
 * 格式化日期。
 *
 * @param {string|Date} value ISO 8601 字符串（后端统一格式）。
 * @param {object} [options] 空值文案与输出风格。
 * @param {string} [options.empty='—'] 空值或无法解析时的文案。
 * @param {'iso'|'locale'|'long'} [options.style='iso'] `iso` → `2026-03-05`；
 *   `locale` → `2026/3/5`；`long` → `2026年3月5日`。
 * @returns {string} 渲染后的日期文本。
 */
export function formatDate(value, options = {}) {
  const { empty = EMPTY, style = 'iso' } = options
  const text = textOf(value)
  if (!text) return empty

  const aware = AWARE_SUFFIX.test(text)
  if (style === 'iso') {
    if (ISO_DATE_ONLY.test(text)) {
      return toDate(`${text}T00:00:00`) ? text : empty
    }
    // 无时区的日期时间按后端约定的墙钟显示；带时区的必须换算成本地日期。
    if (!aware) {
      const match = text.match(ISO_DATE)
      if (match) return match[0]
    }
  }

  const date = toDate(text)
  if (!date) return empty
  if (style === 'iso') return localDateString(date)
  if (style === 'long') {
    return new Intl.DateTimeFormat('zh-CN', {
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    }).format(date)
  }
  return date.toLocaleDateString('zh-CN')
}

/**
 * 格式化日期时间，截到分钟（`2026-03-05 14:30`）。
 *
 * 秒对「最近同步」「AI 解读生成于」这类展示没有信息量，而活动时间原本就截到分钟；
 * 空值返回 `—`，需要别的文案由调用方在三元里给出。
 */
export function formatDateTime(value) {
  const text = textOf(value)
  if (!text) return EMPTY

  if (!AWARE_SUFFIX.test(text)) {
    const match = text.match(ISO_MINUTE)
    if (match && toDate(text)) return match[0].replace('T', ' ')
  }

  const date = toDate(text)
  return date ? localDateTimeString(date) : EMPTY
}

/**
 * 数字千分位。
 *
 * 无法解析的输入按 `0` 处理，而不是哨兵或抛错：计数类展示（座位预约数、三元组数）
 * 响应缺失即「没有记录」，而 `undefined.toLocaleString()` 会直接抛错并中断整块渲染
 * —— 一个渲染错误可以让多个不相干的功能同时看起来坏掉。
 */
export function formatNumber(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num.toLocaleString('zh-CN') : '0'
}

/**
 * 条形图的百分比宽度，返回可直接绑定到 CSS 的字符串（`'42.5%'`）。
 *
 * - 相对最大值换算；`max` 缺失或 ≤ 0 时退化为 `'0%'`；
 * - 下限 1.5%：极小值也要看得见；
 * - 上限 100%：超出容器会溢出，且通常说明调用方传错了 `max`。
 *
 * 返回类型固定为字符串：消费点全是 `:style` 绑定，返回数字的那一类写法会让宽度静默失效。
 * 下限取 1.5% 而不是 4%：粗下限会把「1 篇论文的年份」画得和「3 篇」几乎一样高，
 * 误导比较。
 *
 * @param {number} value 当前项的值。
 * @param {number} max 该系列的最大值。
 * @returns {string} 可直接绑定到 `:style` 的宽度。
 */
export function barPercent(value, max) {
  const num = Number(value)
  const top = Number(max)
  if (!Number.isFinite(num) || !Number.isFinite(top) || top <= 0) return '0%'

  const percent = Math.min(Math.max((num / top) * 100, MIN_BAR_PERCENT), 100)
  return `${Math.round(percent * 10) / 10}%`
}

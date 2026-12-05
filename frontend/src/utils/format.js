/** 展示层的日期与数字格式化 */

const EMPTY = '—'
const ISO_DATE = /^\d{4}-\d{2}-\d{2}/
const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/
const ISO_MINUTE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/
const AWARE_SUFFIX = /(?:Z|[+-]\d{2}:?\d{2})$/

/** 条形图最小可见宽度（%）：计数为 0 也画这么宽，否则「有记录但看不见」 */
const MIN_BAR_PERCENT = 1.5

/** 文本信息 */
function textOf(value) {
  if (value === null || value === undefined) return ''
  return String(value).trim()
}

/** 日期信息 */
function toDate(value) {
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** 书架位置：优先用后端算好的 `shelf_address`，其次拼 Location，最后回退索书号 */
export function shelfText(book) {
  if (!book) return ''
  if (book.shelf_address) return book.shelf_address
  if (book.location) {
    const parts = [`${book.location.floor}F ${book.location.section}区 ${book.location.shelf}架`]
    if (book.location.description) parts.push(book.location.description)
    return parts.join(' · ')
  }
  return book.call_no ? `按索书号 ${book.call_no} 排架` : ''
}

const BEIJING_TIME_ZONE = 'Asia/Shanghai'
const beijingParts = new Intl.DateTimeFormat('en-CA', {
  timeZone: BEIJING_TIME_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

/** beijingParts信息 */
function beijingPartsOf(date) {
  return Object.fromEntries(beijingParts.formatToParts(date).map((part) => [part.type, part.value]))
}

/** 北京时间的 YYYY-MM-DD；带时区的时间按 Asia/Shanghai 换算
 * @param value 参数值
 */
export function beijingDateKey(value) {
  if (value instanceof Date) {
    if (Number.isNaN(value.getTime())) return ''
    const parts = beijingPartsOf(value)
    return `${parts.year}-${parts.month}-${parts.day}`
  }
  const text = textOf(value)
  if (!text) return ''
  // 无时区的日期时间按后端约定就是北京时间墙钟，直接取日期段
  if (!AWARE_SUFFIX.test(text)) {
    if (ISO_DATE_ONLY.test(text)) return text
    const match = text.match(ISO_DATE)
    if (match) return match[0]
  }
  const date = toDate(text)
  if (!date) return ''
  const parts = beijingPartsOf(date)
  return `${parts.year}-${parts.month}-${parts.day}`
}

/** beijing日期时间String信息 */
function beijingDateTimeString(date) {
  const parts = beijingPartsOf(date)
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`
}

/** 解析Beijing信息 */
function parseAsBeijing(value) {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  const text = String(value).trim()
  if (AWARE_SUFFIX.test(text)) return toDate(text)
  let normalized = text.includes('T') ? text : text.replace(' ', 'T')
  if (!normalized.includes('T')) normalized += 'T00:00:00'
  return toDate(`${normalized}+08:00`)
}

/** 格式化日期
 * @param value 参数值
 * @param options 参数值
 */
export function formatDate(value, options = {}) {
  const { empty = EMPTY, style = 'iso' } = options
  const text = textOf(value)
  if (!text) return empty

  if (style === 'iso') {
    if (ISO_DATE_ONLY.test(text)) {
      return toDate(`${text}T00:00:00`) ? text : empty
    }
    // 无时区的日期时间按后端约定的北京时间墙钟显示；带时区的按 Asia/Shanghai 换算
    if (!AWARE_SUFFIX.test(text)) {
      const match = text.match(ISO_DATE)
      if (match) return match[0]
    }
  }

  const date = parseAsBeijing(text)
  if (!date) return empty
  if (style === 'iso') return beijingDateKey(date)
  if (style === 'long') {
    return new Intl.DateTimeFormat('zh-CN', {
      timeZone: BEIJING_TIME_ZONE,
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    }).format(date)
  }
  return new Intl.DateTimeFormat('zh-CN', { timeZone: BEIJING_TIME_ZONE }).format(date)
}

/** 格式化日期时间，截到分钟（`2026-03-05 14:30`）
 * @param value 参数值
 */
export function formatDateTime(value) {
  const text = textOf(value)
  if (!text) return EMPTY

  if (!AWARE_SUFFIX.test(text)) {
    const match = text.match(ISO_MINUTE)
    if (match && parseAsBeijing(text)) return match[0].replace('T', ' ')
  }

  const date = parseAsBeijing(text)
  return date ? beijingDateTimeString(date) : EMPTY
}

/** 数字千分位 */
export function formatNumber(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num.toLocaleString('zh-CN') : '0'
}

/** 条形图的百分比宽度，返回可直接绑定到 CSS 的字符串（`'42.5%'`） */
export function barPercent(value, max) {
  const num = Number(value)
  const top = Number(max)
  if (!Number.isFinite(num) || !Number.isFinite(top) || top <= 0) return '0%'

  const percent = Math.min(Math.max((num / top) * 100, MIN_BAR_PERCENT), 100)
  return `${Math.round(percent * 10) / 10}%`
}

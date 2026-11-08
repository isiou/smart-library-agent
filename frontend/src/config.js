/**
 * 前端全局配置文件
 * 优先读取环境变量 (import.meta.env)，若无则使用默认值
 *
 * 数值型环境变量一律经 `envNumber`：`import.meta.env.VITE_*` 是字符串，直接赋给
 * axios 的 `timeout` 会让它静默失效（字符串比较不报错，但没有超时效果）。
 *
 * 必须先判「到底写没写」再判数值：`Number('') === 0`，只靠 `Number() || fallback`
 * 无法区分「显式写 0」与「留空」，前者会被当成未配置，后者会被当成 0。
 */
const envNumber = (raw, fallback, { allowZero = true } = {}) => {
  const text = String(raw ?? '').trim()
  if (!text) return fallback
  const value = Number(text)
  if (!Number.isFinite(value) || value < 0) return fallback
  // 超时不允许 0：全局不限时会让一个挂住的读请求永远占着，配合重试还会堆积。
  // 单条长请求由各 api 模块的 LONG_REQUEST 逐调用点声明，不需要全局开关。
  if (!allowZero && value === 0) return fallback
  return value
}

const config = {
  // 基础环境配置

  // API 请求基础路径
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || '/api/v1',

  // 网络请求配置

  // 请求超时时间 (毫秒)。上传类请求不用这个值，走 api/client.js 的
  // uploadTimeoutForSize() 按文件体积计算。
  timeout: envNumber(import.meta.env.VITE_API_TIMEOUT, 30000, { allowZero: false }),
  // 请求失败重试次数
  retryCount: envNumber(import.meta.env.VITE_API_RETRY_COUNT, 3),
  // 请求重试延迟 (毫秒)
  retryDelay: envNumber(import.meta.env.VITE_API_RETRY_DELAY, 1000),
}

export default config

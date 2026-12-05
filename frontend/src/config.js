/** 前端全局配置文件 */
const envNumber = (raw, fallback, { allowZero = true } = {}) => {
  const text = String(raw ?? '').trim()
  if (!text) return fallback
  const value = Number(text)
  if (!Number.isFinite(value) || value < 0) return fallback
  // 超时不允许 0：全局不限时会让一个挂住的读请求永远占着，配合重试还会堆积
  if (!allowZero && value === 0) return fallback
  return value
}

const config = {
  // 基础环境配置

  // API 请求基础路径
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || '/api/v1',

  // 网络请求配置

  // 请求超时时间 (毫秒)
  timeout: envNumber(import.meta.env.VITE_API_TIMEOUT, 30000, { allowZero: false }),
  // 请求失败重试次数
  retryCount: envNumber(import.meta.env.VITE_API_RETRY_COUNT, 3),
  // 请求重试延迟 (毫秒)
  retryDelay: envNumber(import.meta.env.VITE_API_RETRY_DELAY, 1000),
}

export default config

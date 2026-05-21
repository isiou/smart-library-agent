/**
 * 前端全局配置文件
 * 优先读取环境变量 (import.meta.env)，若无则使用默认值
 */
export const config = {
  // ==========================================
  // 基础环境配置
  // ==========================================
  // 当前是否为开发环境
  isDev: import.meta.env.DEV,
  // API 请求基础路径
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || '/api/v1',

  // ==========================================
  // 网络请求配置
  // ==========================================
  // 请求超时时间 (毫秒)
  timeout: 30000,
  // 请求失败重试次数
  retryCount: 3,
  // 请求重试延迟 (毫秒)
  retryDelay: 1000,
}

export default config

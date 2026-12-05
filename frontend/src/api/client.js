/** axios 实例与全局错误处理 */
import axios from 'axios'
import config from '../config'
import { getToken } from '../utils/session'
import { handleUnauthorized } from './session'

const client = axios.create({
  baseURL: config.apiBaseUrl,
  timeout: config.timeout,
  headers: { 'Content-Type': 'application/json' },
})

client.interceptors.request.use((reqConfig) => {
  const token = getToken()
  if (token) {
    reqConfig.headers.Authorization = `Bearer ${token}`
    // 迟到的 401 只能清掉它自己那次请求所用的凭据；换号后新登录态不能被它清掉
    reqConfig._authToken = token
  }
  // 上传（FormData）必须让浏览器自己设 Content-Type —— 只有它知道 multipart 的 boundary
  if (typeof FormData !== 'undefined' && reqConfig.data instanceof FormData) {
    delete reqConfig.headers['Content-Type']
  }
  return reqConfig
})

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { config: reqConfig } = error
    // 登录失败不是会话过期：交给全局处理会清空当前身份，并把用户从当前页面 拽到 /chat 重挂登录框
    const isLoginAttempt = reqConfig?.url?.includes('/auth/login')
    if (error.response?.status === 401 && !isLoginAttempt) {
      // 清存储并同步 auth store、拉起登录框，否则界面保持登录态而请求静默失败
      await handleUnauthorized(reqConfig?._authToken)
    } else if (reqConfig) {
      const status = error.response?.status
      // 429 不自动重试：限流要按 Retry-After 退避，固定 1 秒重试只会加重限流
      const canceled = error.code === 'ERR_CANCELED' || error.name === 'CanceledError'
      const timedOut = error.code === 'ECONNABORTED' || /timeout/i.test(error.message || '')
      const isNetworkOrServerError = (!error.response && !canceled && !timedOut) || status >= 500
      const method = reqConfig.method?.toLowerCase()
      // 只重试无副作用的读取
      const isIdempotent = ['get', 'head', 'options'].includes(method)

      if (isNetworkOrServerError && isIdempotent) {
        reqConfig._retryCount = reqConfig._retryCount || 0
        if (reqConfig._retryCount < config.retryCount) {
          reqConfig._retryCount += 1
          console.warn(`Request failed, retrying (${reqConfig._retryCount}/${config.retryCount})...`)
          await new Promise((resolve) => setTimeout(resolve, config.retryDelay))
          return client(reqConfig)
        }
      }
    }
    // 生产环境不输出未处理的错误对象：界面已有统一错误文案，排查走服务端日志； 开发期保留这条输出便于定位
    if (import.meta.env.DEV) {
      console.error('API Error:', error.response?.data || error.message)
    }
    return Promise.reject(error)
  },
)

/** 按上传体积估算客户端超时 */
export function uploadTimeoutForSize(bytes) {
  const size = Number(bytes) || 0
  return 60000 + Math.ceil(size / (256 * 1024)) * 1000
}

/** 把 FastAPI 的 `detail` 值转成可读文本 */
export function detailText(detail) {
  if (!detail) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (typeof item === 'string' ? item : item?.msg || JSON.stringify(item)))
      .join('；')
  }
  return typeof detail === 'object' ? JSON.stringify(detail) : String(detail)
}

/** 从任意错误里取出可展示的中文文案
 * @param error 参数值
 * @param fallback 参数值
 * @param timeoutFallback 参数值
 */
export function extractErrorMessage(error, fallback = '请求失败', timeoutFallback = '请求超时，请稍后重试') {
  const status = error?.response?.status
  const message = typeof error?.message === 'string' ? error.message.trim() : ''

  // 没有响应时 axios 的 message 是英文技术串（Network Error / timeout of 30000ms）
  if (!error?.response) {
    if (error?.code === 'ECONNABORTED' || /timeout/i.test(message)) {
      return timeoutFallback
    }
    if (/network error|failed to fetch|err_network/i.test(message)) {
      return '网络连接失败，请检查网络后重试'
    }
  }

  const fromDetail = detailText(error?.response?.data?.detail)
  if (fromDetail) {
    // 422 的 Pydantic 校验信息是英文技术串；没有中文时给用户一句可操作的提示
    if (status === 422 && !/[\u4e00-\u9fff]/.test(fromDetail)) {
      return fallback === '请求失败' ? '提交内容有误，请检查后重试' : fallback
    }
    return fromDetail
  }
  if (status === 422 || status >= 500) return fallback
  return message || fallback
}

export default client

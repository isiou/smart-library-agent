/**
 * axios 实例与全局错误处理。
 *
 * 两个职责：
 * 1) 请求拦截器统一带上 bearer token（幂等请求在 5xx / 网络错误时自动重试）；
 * 2) 401 交给 `api/session.js`，避免各调用点各写一套「登录过期」逻辑。
 *
 * `extractErrorMessage()` 是错误文案的唯一出口：后端 `detail` 既可能是字符串，
 * 也可能是 422 的校验错误数组，直接往模板里塞会渲染出 `[object Object]`。
 */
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
  }
  // 上传（FormData）必须让浏览器自己设 Content-Type —— 只有它知道 multipart 的
  // boundary。实例默认值是 `application/json`，而 axios 不会替你改掉显式设置的头，
  // 于是服务端收到一个「声明为 JSON 的 multipart 体」：解析不到 file 字段，
  // 直接 422（detail 是校验错误数组，看起来像后端的问题，其实是前端发错了头）。
  if (typeof FormData !== 'undefined' && reqConfig.data instanceof FormData) {
    delete reqConfig.headers['Content-Type']
  }
  return reqConfig
})

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { config: reqConfig } = error
    if (error.response?.status === 401) {
      // 清存储 并且 同步 auth store、拉起登录框。
      // 只做前者会让界面看起来还登录着，而每个请求都在静默失败。
      await handleUnauthorized()
    } else if (reqConfig) {
      const status = error.response?.status
      const isNetworkOrServerError = !error.response || status >= 500 || status === 429
      const method = reqConfig.method?.toLowerCase()
      const isIdempotent = ['get', 'head', 'options', 'put', 'delete'].includes(method)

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
    console.error('API Error:', error.response?.data || error.message)
    return Promise.reject(error)
  },
)

/**
 * 把 FastAPI 的 `detail` 值转成可读文本。
 *
 * - 字符串：直接用；
 * - 数组（422 校验错误）：取每项的 `msg` 用「；」连接 —— 直接 `String()` 只会得到
 *   `[object Object]`，这是表单校验失败时最容易看到的坏文案；
 * - 对象：`JSON.stringify`，至少不丢信息；
 * - 空值：返回 `''`，由调用方决定兜底文案。
 */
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

/**
 * 从任意错误里取出可展示的中文文案。
 *
 * 取错误文案只有这一个出口：各视图 / store / 组件里手写的
 * `e.response?.data?.detail || e.message || '…'` 有两个缺口 —— 422 的 `detail` 是
 * 校验错误数组，以及 `detail` 为对象时，直接落到模板都会渲染成 `[object Object]`。
 * 所有调用点都应经此函数取错误文案。
 *
 * 顺序：422/detail → `error.message` → `fallback`。
 *
 * @param {unknown} error axios 错误、`Error`，或任意值。
 * @param {string} [fallback='请求失败'] 兜底文案。
 * @returns {string} 可直接渲染的错误文案。
 */
export function extractErrorMessage(error, fallback = '请求失败') {
  const fromDetail = detailText(error?.response?.data?.detail)
  if (fromDetail) return fromDetail

  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  return message || fallback
}

export default client

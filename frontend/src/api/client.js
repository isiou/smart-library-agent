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
    // 迟到的 401 只能清掉它自己那次请求所用的凭据；换号后新登录态不能被它清掉。
    reqConfig._authToken = token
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
    // 登录失败不是会话过期：交给全局处理会清空当前身份，并把用户从当前页面
    // 拽到 /chat 重挂登录框。
    const isLoginAttempt = reqConfig?.url?.includes('/auth/login')
    if (error.response?.status === 401 && !isLoginAttempt) {
      // 清存储 并且 同步 auth store、拉起登录框。
      // 只做前者会让界面看起来还登录着，而每个请求都在静默失败。
      await handleUnauthorized(reqConfig?._authToken)
    } else if (reqConfig) {
      const status = error.response?.status
      // 429 不自动重试：限流要按 Retry-After 退避，固定 1 秒重试只会加重限流。
      // 取消与超时也不是网络故障：超时重试三次会把 30s 等待放大到两分钟。
      const canceled = error.code === 'ERR_CANCELED' || error.name === 'CanceledError'
      const timedOut = error.code === 'ECONNABORTED' || /timeout/i.test(error.message || '')
      const isNetworkOrServerError = (!error.response && !canceled && !timedOut) || status >= 500
      const method = reqConfig.method?.toLowerCase()
      // 只重试无副作用的读取。PUT/DELETE 虽然语义幂等，但「请求已成功、响应丢失」
      // 时重试会得到 404，调用方会把已经成功的数据删除当成失败。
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
    // 生产环境不往控制台刷未消化的错误对象：界面已有统一错误文案，
    // 排查走服务端日志；开发期保留这条输出便于定位。
    if (import.meta.env.DEV) {
      console.error('API Error:', error.response?.data || error.message)
    }
    return Promise.reject(error)
  },
)

/**
 * 按上传体积估算客户端超时。
 *
 * 上传类请求的耗时与体积近似线性（上行传输 + 落盘 + 页数/正文抽取），不能用
 * 全局 30s，也不能用 `timeout: 0`：后者会丢掉唯一的挂起保护，TCP 半断时界面
 * 永远停在「上传中」，用户连重试的出口都没有。
 *
 * 下限 60s 覆盖慢网下的小文件握手；再按约 256 KB/s 的保守上行速度追加。
 * 50 MB 得到 260s，10 MB 得到 100s。
 *
 * @param {number} bytes 文件字节数。
 * @returns {number} 毫秒。
 */
export function uploadTimeoutForSize(bytes) {
  const size = Number(bytes) || 0
  return 60000 + Math.ceil(size / (256 * 1024)) * 1000
}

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
 * @param {string} [timeoutFallback='请求超时，请稍后重试'] 超时专用文案；上传类调用
 *   需要它，因为超时与普通读超时的后果不同（服务端可能已经落盘）。
 * @returns {string} 可直接渲染的错误文案。
 */
export function extractErrorMessage(error, fallback = '请求失败', timeoutFallback = '请求超时，请稍后重试') {
  const status = error?.response?.status
  const message = typeof error?.message === 'string' ? error.message.trim() : ''

  // 没有响应时 axios 的 message 是英文技术串（Network Error / timeout of 30000ms）。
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
    // 422 的 Pydantic 校验信息是英文技术串；没有中文时给用户一句可操作的提示。
    if (status === 422 && !/[\u4e00-\u9fff]/.test(fromDetail)) {
      return fallback === '请求失败' ? '提交内容有误，请检查后重试' : fallback
    }
    return fromDetail
  }
  if (status === 422 || status >= 500) return fallback
  return message || fallback
}

export default client

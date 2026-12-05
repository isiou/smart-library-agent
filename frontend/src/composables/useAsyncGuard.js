/** 异步调用的加载态与错误态包装，是页面级异步加载的唯一入口，新增视图不要自建 guard() */
import { ref } from 'vue'
import { extractErrorMessage } from '../api/client'

/** 参数 `fallback` 是错误对象里没有任何可展示信息时的兜底文案
 * @param fallback 参数值
 */
export function useAsyncGuard(fallback = '加载失败') {
  const loading = ref(false)
  const error = ref('')
  const latestSeqs = new Map()
  let pending = 0

  /** `latest` 为 true 时，只有最后一次 latest 调用允许写结果与复位加载态 ——
   * @param fn 参数值
   */
  async function run(fn, { latest = false, latestKey = 'default' } = {}) {
    let ticket = 0
    if (latest) {
      ticket = (latestSeqs.get(latestKey) || 0) + 1
      latestSeqs.set(latestKey, ticket)
    }
    const isCurrent = () => !latest || ticket === latestSeqs.get(latestKey)

    loading.value = true
    pending += 1
    error.value = ''
    try {
      const value = await fn()
      if (!isCurrent()) return undefined
      return value
    } catch (e) {
      // 过期请求的错误同样丢掉：它的失败与新请求的展示无关
      if (!isCurrent()) return undefined
      error.value = extractErrorMessage(e, fallback)
      return undefined
    } finally {
      pending -= 1
      // loading 只取决于「是否还有请求在途」，与结果是否过期无关
      if (pending === 0) loading.value = false
    }
  }

  return { loading, error, run }
}

/**
 * 异步调用的加载态与错误态包装，是页面级异步加载的唯一入口，新增视图不要自建 guard()。
 *
 * 视图里「取数据 → 失败就显示错误」这段样板只写一份，不要在每个页面各抄一遍：
 * 4 份重复实现里只有 3 份管 `loading`，而调用方全都依赖返回值是否为空来判断
 * 失败与否 —— 少管 `loading` 的那一份会让页面永远停在「加载中」。
 *
 * 失败不抛出
 *
 * `run` 失败时把可展示的文案写进 `error` 并返回 `undefined`，不重新抛出。
 * 调用点的写法都是「拿到数据就赋值、拿不到就保持原样」，错误已经由 `error`
 * 呈现给用户；再抛一次只会变成未处理的 Promise 拒绝 —— 控制台多一行噪音，
 * 而 Vue 不会把它显示给用户。
 */
import { ref } from 'vue'
import { extractErrorMessage } from '../api/client'

/**
 * @param {string} [fallback='加载失败'] 错误对象里没有任何可展示信息时的兜底文案。
 * @returns {{ loading: import('vue').Ref<boolean>, error: import('vue').Ref<string>,
 *   run: <T>(fn: () => Promise<T>, opts?: { latest?: boolean, latestKey?: string }) => Promise<T|undefined> }}
 */
export function useAsyncGuard(fallback = '加载失败') {
  const loading = ref(false)
  const error = ref('')
  const latestSeqs = new Map()
  let pending = 0

  /**
   * `latest` 为 true 时，只有最后一次 latest 调用允许写结果与复位加载态 ——
   * 用在「同一块数据会被连续刷新」的场合（搜索、翻页、切筛选）：先发的那次可能
   * 后到，慢响应会把新结果覆盖成旧条件下的数据。
   *
   * 非 latest 调用不参与序号竞争：它们互不相干，也不会让在途的 latest 调用失效 ——
   * 回归绊线：两者共用一个序号时，「页面主数据加载中顺手点了另一个按钮」会把主
   * 数据的结果判成过期并静默丢弃，页面于是显示空列表且没有错误提示。
   *
   * 并发取多份不同数据时（`Promise.all([run(a), run(b)])`）必须留 false。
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
      // loading 只取决于「是否还有请求在途」，与结果是否过期无关。
      // 回归绊线：旧 latest 最后完成时 isCurrent=false，若把复位也绑在 isCurrent 上，
      // loading 会永久停在 true，整个页面再也没有「加载完成」。
      if (pending === 0) loading.value = false
    }
  }

  return { loading, error, run }
}

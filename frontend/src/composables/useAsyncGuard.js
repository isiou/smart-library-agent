/**
 * 异步调用的加载态与错误态包装。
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
 *   run: <T>(fn: () => Promise<T>, opts?: { latest?: boolean }) => Promise<T|undefined> }}
 */
export function useAsyncGuard(fallback = '加载失败') {
  const loading = ref(false)
  const error = ref('')
  let seq = 0

  /**
   * `latest` 为 true 时，只有最后一次调用允许写结果与复位加载态 —— 用在
   * 「同一块数据会被连续刷新」的场合（搜索、翻页、切筛选）：先发的那次可能
   * 后到，慢响应会把新结果覆盖成旧条件下的数据。
   *
   * 并发取多份不同数据时（`Promise.all([run(a), run(b)])`）必须留 false，
   * 否则先发起的几次都会被后来的序号判成过期。
   */
  async function run(fn, { latest = false } = {}) {
    const ticket = ++seq
    const isCurrent = () => !latest || ticket === seq

    loading.value = true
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
      if (isCurrent()) loading.value = false
    }
  }

  return { loading, error, run }
}

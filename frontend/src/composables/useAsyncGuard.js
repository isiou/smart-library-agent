/**
 * 异步调用的加载态与错误态包装（替换 4 份各写一遍的局部 `guard`）。
 *
 * ## 失败不抛出
 *
 * `run` 失败时把可展示的文案写进 `error` 并返回 `undefined`，**不重新抛出**。
 * 4 个调用点的写法都是「拿到数据就赋值、拿不到就保持原样」，错误已经由 `error`
 * 呈现给用户；再抛一次只会变成未处理的 Promise 拒绝 —— 控制台多一行噪音，
 * 而 Vue 不会把它显示给用户。
 *
 * 顺带修掉一处真实的不一致：4 份实现里只有 3 份管 `loading`，
 * 而调用方全都依赖 `run()` 返回空值来判断失败。
 */
import { ref } from 'vue'
import { extractErrorMessage } from '../api/client'

/**
 * @param {string} [fallback='加载失败'] 错误对象里没有任何可展示信息时的兜底文案。
 * @returns {{ loading: import('vue').Ref<boolean>, error: import('vue').Ref<string>,
 *   run: <T>(fn: () => Promise<T>) => Promise<T|undefined> }}
 */
export function useAsyncGuard(fallback = '加载失败') {
  const loading = ref(false)
  const error = ref('')

  async function run(fn) {
    loading.value = true
    error.value = ''
    try {
      return await fn()
    } catch (e) {
      error.value = extractErrorMessage(e, fallback)
      return undefined
    } finally {
      loading.value = false
    }
  }

  return { loading, error, run }
}

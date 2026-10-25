/** 应用级致命错误状态：渲染异常或动态 chunk 加载失败时显示兜底页，而不是白屏。 */
import { ref } from 'vue'

export const fatalError = ref('')

export function reportFatalError(message = '页面发生错误，请刷新后重试。') {
  fatalError.value = message
}

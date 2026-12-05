/** 全局轻提示的唯一状态源 */
import { ref } from 'vue'

const items = ref([])
let seq = 0

/** 给用户看的一句话由 `message` 传入，不含技术细节；`type` 取 success / error / */
export function notify(message, type = 'success', { duration = 4000 } = {}) {
  if (!message) return 0
  const id = ++seq
  // 同一次操作重复提示时只保留最新一条，避免堆叠成一片
  items.value = [...items.value.filter((item) => item.message !== message), { id, message, type }]
  if (duration > 0 && typeof window !== 'undefined') {
    window.setTimeout(() => dismiss(id), duration)
  }
  return id
}

/** 移除一条轻提示；id 不存在时无副作用 */
export function dismiss(id) {
  items.value = items.value.filter((item) => item.id !== id)
}

/** 轻提示队列与操作；与直接调用 `notify` / `dismiss` 等价 */
export function useNotice() {
  return { items, notify, dismiss }
}

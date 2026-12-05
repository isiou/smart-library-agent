/** 限高滚动容器的自动跟随组合式函数：内容增长时跟随，用户翻看时让位 */
import { nextTick, onMounted, ref, watch } from 'vue'

/** 让一个限高滚动容器在内容增长时自动跟随到底部
 * @param source 参数值
 */
export function useAutoScroll(source, { deep = false, threshold = 24 } = {}) {
  const scrollRef = ref(null)
  const follow = ref(true)

  /** 判断NearBottom信息 */
  function isNearBottom(el) {
    return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold
  }

  /** 滚动信息 */
  function onScroll() {
    const el = scrollRef.value
    if (el) follow.value = isNearBottom(el)
  }

  /** 滚动Bottom信息 */
  function scrollToBottom(force = false) {
    const el = scrollRef.value
    if (!el) return
    if (force) follow.value = true
    if (!follow.value) return
    el.scrollTop = el.scrollHeight
  }

  watch(
    source,
    async () => {
      await nextTick()
      scrollToBottom()
    },
    { deep },
  )

  onMounted(async () => {
    await nextTick()
    scrollToBottom(true)
  })

  return { scrollRef, onScroll, scrollToBottom }
}

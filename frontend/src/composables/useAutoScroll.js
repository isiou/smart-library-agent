/** 限高滚动容器的自动跟随组合式函数：内容增长时跟随，用户翻看时让位。 */
import { nextTick, onMounted, ref, watch } from 'vue'

/**
 * 让一个限高滚动容器在内容增长时自动跟随到底部。
 *
 * 关键约束：用户主动向上翻看时不能把视口拽回底部。只有滚动位置仍在
 * 底部附近（阈值内）才继续跟随；用户回到底部后自动恢复跟随。
 * 思考块与思考时间线共用这一套行为，避免两处各写一份后表现不一致。
 */
export function useAutoScroll(source, { deep = false, threshold = 24 } = {}) {
  const scrollRef = ref(null)
  const follow = ref(true)

  function isNearBottom(el) {
    return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold
  }

  function onScroll() {
    const el = scrollRef.value
    if (el) follow.value = isNearBottom(el)
  }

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

<script setup>
/**
 * 「已思考」折叠块：显示模型的思考过程与耗时。
 *
 * 交互参考主流对话产品：
 * - **思考中自动展开**，就地滚动显示推理文本（否则用户只看到页面卡住）；
 * - **回答开始后自动收起**，只留一行「已思考（用时 N 秒）」——
 *   答案才是用户要读的东西，思考过程默认不该占着屏幕；
 * - 随时可以手动展开回看，手动操作过之后不再被自动收起覆盖。
 *
 * 思考内容用 `white-space: pre-wrap` 直接呈现：它是模型的原始推理，
 * 不是给读者看的成品，套 Markdown 渲染反而会把推理里的中间结论渲染成正文样式。
 */
import { computed, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import { useAutoScroll } from '../../composables/useAutoScroll'

const props = defineProps({
  /** 思考正文。空串表示这一轮没有思考内容（未开深度思考）。 */
  text: { type: String, default: '' },
  /** 思考用时（秒）。思考中为 null。 */
  seconds: { type: Number, default: null },
  /** 是否仍在思考（回答还没开始）。 */
  active: { type: Boolean, default: false },
})

// null = 跟随自动策略；true/false = 用户手动指定过，不再自动改
const manualOpen = ref(null)

const open = computed(() => {
  if (manualOpen.value !== null) return manualOpen.value
  return props.active
})

// 回答一开始就收起（只在用户没手动操作过时）
watch(
  () => props.active,
  (active) => {
    if (!active && manualOpen.value === null) manualOpen.value = null
  },
)

function toggle() {
  manualOpen.value = !open.value
}

// 展开时强制回到底部；内容增长时只在用户本来就在底部附近才跟随。
const { scrollRef, onScroll, scrollToBottom } = useAutoScroll(() => props.text)
watch(
  open,
  (value) => {
    if (value) scrollToBottom(true)
  },
  { flush: 'post' },
)

const label = computed(() => {
  if (props.active) return '思考中…'
  if (props.seconds) return `已思考（用时 ${props.seconds} 秒）`
  return '已思考'
})
</script>

<template>
  <div v-if="text" class="reasoning" :class="{ active }">
    <button class="reasoning-head" type="button" :aria-expanded="open" @click="toggle">
      <span class="reasoning-icon">
        <AppIcon v-if="active" name="loader" :size="14" />
        <AppIcon v-else name="target" :size="14" />
      </span>
      <span class="reasoning-label">{{ label }}</span>
      <span class="reasoning-caret" :class="{ open }" aria-hidden="true">›</span>
    </button>
    <div v-if="open" ref="scrollRef" class="reasoning-body" @scroll="onScroll">{{ text }}</div>
  </div>
</template>
<style scoped>
.reasoning {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}

/* 页眉**不加底色**，也**不铺满整行**。
 *
 * 铺满 + 灰底会变成一条几乎没有内容的横条（只剩左边一行字和右边一个孤零零的
 * 箭头），在一段回答上方显得很空；而它的灰色又和工具卡片同色，两块会糊在一起。
 * 现在它只是一行低调的文字，箭头紧跟在文字后面，展开时正文才有底色。 */
.reasoning-head {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  max-width: 100%;
  /* 负外边距让文字与上方回答左侧对齐，同时保留舒适的点击区域 */
  margin-left: -8px;
  padding: 4px 8px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.reasoning-head:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.reasoning-head:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.reasoning-icon {
  display: inline-flex;
  color: var(--color-primary);
  flex-shrink: 0;
}

.reasoning.active .reasoning-icon {
  animation: reasoning-spin 1.1s linear infinite;
}

@keyframes reasoning-spin {
  to {
    transform: rotate(360deg);
  }
}

.reasoning-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reasoning-caret {
  flex-shrink: 0;
  font-size: 15px;
  line-height: 1;
  transform: rotate(90deg);
  transition: transform var(--transition-fast);
}

.reasoning-caret.open {
  transform: rotate(-90deg);
}

/* 展开的正文：只有它需要底色和左边线，用来表明「这段是思考，不是回答」 */
.reasoning-body {
  width: 100%;
  max-height: 320px;
  overflow-y: auto;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  border-left: 2px solid var(--color-border);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.75;
  /* 思考是模型的原始推理，保留它自己的换行 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  scrollbar-width: thin;
}

@media (prefers-reduced-motion: reduce) {
  .reasoning.active .reasoning-icon {
    animation: none;
  }
}
</style>

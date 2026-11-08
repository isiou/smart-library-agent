<script setup>
/**
 * 共享骨架屏：之前 5 个页面各写一份、4 套动画名、1.2s/1.4s 两种时长。
 * 这里只出「占位形状」，颜色、圆角、节奏全部取 style.css 令牌，
 * 动画用透明度变化而不是位移，避免加载完成时内容「跳一下」。
 *
 * 形状要尽量贴近真实卡片高度；整块的动画由全局 reduced-motion 兜底覆盖，
 * 组件里不再写第二份 prefers-reduced-motion 规则。
 */
defineProps({
  rows: { type: Number, default: 3 },
  /** list 带左侧缩略块；card 是纯卡片；text 只出两行文字 */
  variant: { type: String, default: 'list' },
  /** default 用全局 slate 令牌；dh 是数字人文暖纸主题（特藏展厅 / 详情抽屉） */
  theme: { type: String, default: 'default' },
  label: { type: String, default: '正在加载' },
})
</script>

<template>
  <div class="skeleton" :class="{ 'skeleton--dh': theme === 'dh' }" role="status" :aria-label="label">
    <span class="sr-only">{{ label }}</span>
    <div
      v-for="n in rows"
      :key="n"
      class="skeleton-row"
      :class="`skeleton-row--${variant}`"
      aria-hidden="true"
    >
      <span v-if="variant !== 'text'" class="skeleton-thumb" />
      <span class="skeleton-lines">
        <span class="skeleton-line skeleton-line--title" />
        <span class="skeleton-line" />
        <span v-if="variant !== 'text'" class="skeleton-line skeleton-line--short" />
      </span>
    </div>
  </div>
</template>

<style scoped>
.skeleton {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  width: 100%;
}

.skeleton-row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.skeleton-row--text,
.skeleton-row--card {
  border: 0;
  background: transparent;
  padding: 0;
}

.skeleton-thumb {
  flex-shrink: 0;
  width: 48px;
  height: 64px;
  border-radius: var(--radius-sm);
  background: var(--color-inset);
  animation: skeletonPulse var(--duration-slow) var(--ease-standard) infinite alternate;
}

.skeleton-lines {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.skeleton-line {
  height: 10px;
  border-radius: var(--radius-xs);
  background: var(--color-inset);
  animation: skeletonPulse var(--duration-slow) var(--ease-standard) infinite alternate;
}

.skeleton-line--title {
  width: 56%;
  height: 14px;
}

.skeleton-line--short {
  width: 32%;
}

.skeleton-row:nth-child(even) .skeleton-line,
.skeleton-row:nth-child(even) .skeleton-thumb {
  animation-delay: var(--duration-fast);
}

/* 数字人文暖纸主题：结构与动画和 default 完全一致，只换底色与描边。
   之前特藏展厅（shimmer）与详情抽屉（pulse）各写一份骨架、宽高与节奏各自漂移，
   现在统一到这里；在 `.special-view` 作用域与 Teleport 出去的抽屉里都成立。 */
.skeleton--dh .skeleton-row {
  border-color: var(--dh-line);
  background: var(--dh-surface);
}

.skeleton--dh .skeleton-thumb,
.skeleton--dh .skeleton-line {
  background: var(--dh-surface-2);
}

@keyframes skeletonPulse {
  from {
    opacity: 0.55;
  }

  to {
    opacity: 1;
  }
}
</style>

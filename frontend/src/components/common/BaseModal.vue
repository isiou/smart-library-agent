<script setup>
/**
 * 弹窗外壳（Teleport 到 body）。
 *
 * 为什么要抽出来：弹窗外壳在本项目里被复制了 5 份，遮罩色两种、z-index 三种
 * （1000 / 60 / 50）。z-index 不一致不是审美问题 —— 抽展的 60 比侧栏（200）还低，
 * 两者同时出现就会互相盖住。这里复用 style.css 里已有的 `.modal-overlay`
 * （z-index 1000、`--overlay-bg`、模糊遮罩），不另立一套。
 *
 * 关闭方式只有两种：点遮罩、按 Esc。两者都发 `close` 事件交给调用方处理，
 * 组件自己不持有任何业务状态。
 */
import { onMounted, onUnmounted } from 'vue'

import AppIcon from './AppIcon.vue'

defineProps({
  /** 可选标题：提供后作为 aria-label，并在未提供 header 插槽时渲染默认头部。 */
  title: { type: String, default: '' },
  /** center（默认）/ right：right 为贴右满高的抽展形态。 */
  align: { type: String, default: 'center' },
  /** 面板最大宽度（CSS 值）。留空用样式表默认的 560px。 */
  maxWidth: { type: String, default: '' },
  /**
   * 面板不留内边距、不自己滚动，交给插槽内容排版。
   * 「头部固定 + 正文滚动」的弹窗必须用它，否则整个面板一起滚，头部会被滚走。
   */
  flush: { type: Boolean, default: false },
})

const emit = defineEmits(['close'])

function onKeydown(e) {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div
      class="modal-overlay"
      :class="{ 'modal-overlay--right': align === 'right' }"
      @click.self="emit('close')"
    >
      <div
        class="modal-panel base-panel"
        :class="{ 'base-panel--flush': flush || align === 'right', 'base-panel--right': align === 'right' }"
        role="dialog"
        aria-modal="true"
        :aria-label="title || undefined"
        :style="maxWidth ? { maxWidth } : null"
      >
        <slot name="header">
          <header v-if="title" class="base-head">
            <h3>{{ title }}</h3>
            <button type="button" class="base-close" aria-label="关闭" @click="emit('close')">
              <AppIcon name="x" :size="16" />
            </button>
          </header>
        </slot>
        <slot />
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 关闭按钮普遍是绝对定位的，需要一个定位上下文 */
.base-panel {
  position: relative;
}

/* 头部固定、只有正文滚动：面板自身不滚也不留白，高度上限交给内容（它自己的 max-height） */
.base-panel--flush {
  padding: 0;
  overflow: hidden;
  max-height: none;
  display: flex;
  flex-direction: column;
}

/* 抽展形态：贴右满高 */
.base-panel--right {
  width: 100%;
  max-width: 680px;
  height: 100%;
  border-radius: 0;
  box-shadow: var(--shadow-overlay);
}

.base-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.base-close {
  background: none;
  border: none;
  padding: 2px;
  border-radius: var(--radius-sm);
  color: var(--color-text-muted);
  display: inline-flex;
  flex-shrink: 0;
}

.base-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}
</style>

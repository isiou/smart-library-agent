<script setup>
/**
 * 全局轻提示的唯一渲染点，挂在 App.vue 里。
 * 只做一次性反馈，不承接交互；层级用 --z-toast（高于模态，低于无）。
 */
import { dismiss, useNotice } from '../../composables/useNotice'
import AppIcon from './AppIcon.vue'

const { items } = useNotice()
</script>

<template>
  <div v-if="items.length" class="notice-host" role="region" aria-label="操作提示" aria-live="polite">
    <div
      v-for="item in items"
      :key="item.id"
      class="notice-toast"
      :class="`notice-toast--${item.type}`"
      role="status"
    >
      <AppIcon name="info" :size="16" />
      <span class="notice-toast-text">{{ item.message }}</span>
      <button type="button" class="notice-toast-close" aria-label="关闭提示" @click="dismiss(item.id)">
        ×
      </button>
    </div>
  </div>
</template>

<style scoped>
.notice-host {
  position: fixed;
  top: calc(var(--navbar-height) + var(--space-3));
  right: var(--space-6);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  max-width: min(360px, calc(100vw - var(--space-8)));
  pointer-events: none;
}

.notice-toast {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  box-shadow: var(--shadow-overlay);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  pointer-events: auto;
  animation: fadeIn var(--duration-fast) var(--ease-standard);
}

.notice-toast--success {
  border-color: var(--color-success);
  color: var(--color-success-text);
}

.notice-toast--error {
  border-color: var(--color-error);
  color: var(--color-error-text);
}

.notice-toast--warning {
  border-color: var(--color-warning);
  color: var(--color-warning-text);
}

.notice-toast--info {
  border-color: var(--color-info);
  color: var(--color-info-text);
}

.notice-toast-text {
  flex: 1;
  min-width: 0;
}

.notice-toast-close {
  flex-shrink: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font-size: var(--text-lg);
  line-height: 1;
  padding: 0 var(--space-1);
}

@media (max-width: 640px) {
  .notice-host {
    right: var(--space-3);
    left: var(--space-3);
    max-width: none;
  }
}
</style>

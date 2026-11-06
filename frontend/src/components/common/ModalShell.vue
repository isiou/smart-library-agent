<script setup>
/**
 * 弹窗内容壳：固定头部 / 可滚动正文 / 固定底部动作。
 *
 * 外壳语义（遮罩、焦点陷阱、Esc、焦点归还、z-index）全部来自 `BaseModal`，
 * 这里只补「头部 + 正文 + 底部」的布局，避免每个页面各写一套 `.dialog`。
 */
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '' },
  maxWidth: { type: String, default: '720px' },
  /** 面板主题类名，例如数字人文的 `dh-modal`。 */
  panelClass: { type: String, default: '' },
})

const emit = defineEmits(['close'])
</script>

<template>
  <BaseModal
    v-if="show"
    :title="title || undefined"
    :max-width="maxWidth"
    :panel-class="panelClass"
    headerless
    flush
    @close="emit('close')"
  >
    <div class="modal-shell">
      <header class="modal-shell-head">
        <h3>{{ title }}</h3>
        <button type="button" class="modal-shell-close" aria-label="关闭" @click="emit('close')">
          <AppIcon name="x" :size="18" />
        </button>
      </header>
      <div class="modal-shell-body">
        <slot />
      </div>
      <footer v-if="$slots.footer" class="modal-shell-foot">
        <slot name="footer" />
      </footer>
    </div>
  </BaseModal>
</template>

<style scoped>
.modal-shell {
  display: flex;
  flex-direction: column;
  max-height: 85vh;
  max-height: 85dvh;
  min-height: 0;
}

.modal-shell-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-5) var(--space-5) 0;
  flex-shrink: 0;
}

.modal-shell-head h3 {
  font-size: var(--text-display-sm);
  font-weight: var(--weight-regular);
  line-height: 1.3;
}

.modal-shell-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  margin: -4px -4px 0 0;
  padding: 0;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.modal-shell-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.modal-shell-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-5);
}

.modal-shell-foot {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--color-border);
  flex-shrink: 0;
}
</style>

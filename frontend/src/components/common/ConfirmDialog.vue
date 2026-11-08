<script setup>
/**
 * 确认框。外壳一律走 BaseModal：`role="dialog"`、`aria-modal`、Esc 关闭、
 * Tab 焦点陷阱与关闭后的焦点归还都在那里，这里只管内容与两个动作。
 */
import { useId } from 'vue'
import BaseModal from './BaseModal.vue'
import AppIcon from './AppIcon.vue'

defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '确定要执行此操作吗？' },
  /** 动作失败时的报错：显示在确认框内部，而不是页面横幅 —— 横幅会被本弹窗的遮罩挡住。 */
  error: { type: String, default: '' },
  /** 确认动作进行中：禁用两个按钮并把确认键换成进行中文案。 */
  busy: { type: Boolean, default: false },
  /** 危险操作的确认键用具体动词（删除 / 清空 / 重建），比统一的「确认」更可预期。 */
  confirmLabel: { type: String, default: '确认' },
  busyLabel: { type: String, default: '处理中…' },
  /** `danger` 只留给删除、清空等不可撤销动作；同步、重算等普通确认用中性主按钮。 */
  tone: { type: String, default: 'neutral' },
  /** 透传给 BaseModal 的面板类；数字人文页传 `dh-modal` 接回暖色弹窗主题。 */
  panelClass: { type: String, default: '' },
})

const emit = defineEmits(['confirm', 'cancel'])

// describedby 与元素 id 必须同源生成：固定 id 会在同页多实例时产生重复 id，
// 读屏把第一个实例的错误说明当成所有确认框的描述。
const messageId = useId()
</script>

<template>
  <BaseModal
    v-if="show"
    :title="title"
    max-width="400px"
    :panel-class="panelClass"
    :describedby="messageId"
    @close="!busy && emit('cancel')"
  >
    <p :id="messageId">{{ message }}</p>
    <p v-if="error" class="confirm-error" role="alert">
      <AppIcon name="info" :size="14" />
      <span>{{ error }}</span>
    </p>
    <div class="actions" :aria-busy="busy">
      <button class="btn btn-secondary" :disabled="busy" @click="emit('cancel')">取消</button>
      <button
        class="btn"
        :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
        :disabled="busy"
        @click="emit('confirm')"
      >
        {{ busy ? busyLabel : confirmLabel }}
      </button>
    </div>
  </BaseModal>
</template>

<style scoped>
p {
  color: var(--color-text-secondary);
  font-size: var(--text-base);
  margin-bottom: var(--space-5);
}

.confirm-error {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-error-bg);
  color: var(--color-error-text);
  font-size: var(--text-sm);
  margin: calc(-1 * var(--space-3)) 0 var(--space-4);
}
</style>

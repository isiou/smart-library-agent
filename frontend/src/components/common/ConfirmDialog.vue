<script setup>
/**
 * 确认框。外壳一律走 BaseModal：`role="dialog"`、`aria-modal`、Esc 关闭、
 * Tab 焦点陷阱与关闭后的焦点归还都在那里，这里只管内容与两个动作。
 */
import BaseModal from './BaseModal.vue'

defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '确定要执行此操作吗？' },
})

const emit = defineEmits(['confirm', 'cancel'])
</script>

<template>
  <BaseModal v-if="show" :title="title" max-width="400px" @close="emit('cancel')">
    <template #header>
      <h3>{{ title }}</h3>
    </template>
    <p>{{ message }}</p>
    <div class="actions">
      <button class="btn btn-secondary" @click="emit('cancel')">取消</button>
      <button class="btn btn-danger" @click="emit('confirm')">确认</button>
    </div>
  </BaseModal>
</template>

<style scoped>
p {
  color: var(--color-text-secondary);
  font-size: var(--text-base);
  margin-bottom: var(--space-5);
}
</style>

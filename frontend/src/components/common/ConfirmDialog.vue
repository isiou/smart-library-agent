<script setup>
defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '确定要执行此操作吗？' },
})

const emit = defineEmits(['confirm', 'cancel'])
</script>

<template>
  <teleport to="body">
    <div v-if="show" class="modal-overlay" @click.self="emit('cancel')">
      <div class="modal-panel" style="max-width: 400px">
        <h3>{{ title }}</h3>
        <p>{{ message }}</p>
        <div class="actions">
          <button class="btn btn-secondary" @click="emit('cancel')">取消</button>
          <button class="btn btn-danger" @click="emit('confirm')">确认</button>
        </div>
      </div>
    </div>
  </teleport>
</template>

<style scoped>
p {
  color: var(--color-text-secondary);
  font-size: var(--text-base);
  margin-bottom: var(--space-5);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
}
</style>

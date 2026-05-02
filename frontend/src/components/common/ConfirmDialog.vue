<script setup>
defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '确定要执行此操作吗？' },
})
const emit = defineEmits(['confirm', 'cancel'])
</script>

<template>
  <div v-if="show" class="dialog-overlay" @click.self="emit('cancel')">
    <div class="dialog-box">
      <h3>{{ title }}</h3>
      <p>{{ message }}</p>
      <div class="dialog-actions">
        <button class="btn-cancel" @click="emit('cancel')">取消</button>
        <button class="btn-confirm" @click="emit('confirm')">确认</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dialog-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.dialog-box {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  min-width: 360px;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
}
.dialog-box h3 {
  font-size: 16px;
  margin-bottom: 8px;
}
.dialog-box p {
  color: var(--text-secondary);
  font-size: 14px;
  margin-bottom: 20px;
}
.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.btn-cancel {
  padding: 8px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg);
  color: var(--text);
  font-size: 14px;
}
.btn-confirm {
  padding: 8px 16px;
  border: none;
  border-radius: var(--radius);
  background: var(--error);
  color: #fff;
  font-size: 14px;
}
</style>

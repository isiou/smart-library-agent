<script setup>
import AppIcon from '../common/AppIcon.vue'

defineProps({
  step: { type: Object, default: null },
})
</script>

<template>
  <div v-if="step" class="step-pill" :class="step.status">
    <AppIcon v-if="step.status === 'running'" name="loader" :size="12" class="step-icon" />
    <AppIcon v-else name="check-circle" :size="12" class="step-icon" />
    <span>{{ step.text }}</span>
  </div>
</template>

<style scoped>
.step-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 12px;
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: 500;
  animation: fadeIn var(--transition-fast) ease;
}

.step-pill.running {
  background: var(--color-warning-bg);
  color: var(--color-warning);
  border: 1px solid var(--color-warning);
}

.step-pill.done {
  background: var(--color-success-bg);
  color: var(--color-success);
  border: 1px solid var(--color-success);
  opacity: 0.8;
}

.step-icon {
  flex-shrink: 0;
}
</style>

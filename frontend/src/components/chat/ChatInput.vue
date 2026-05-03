<script setup>
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const emit = defineEmits(['send'])
const props = defineProps({
  disabled: { type: Boolean, default: false },
})

const input = ref('')

function handleSend() {
  const text = input.value.trim()
  if (!text || props.disabled) return
  emit('send', text)
  input.value = ''
}
</script>

<template>
  <div class="chat-input">
    <textarea
      v-model="input"
      class="input-area"
      placeholder="输入您的问题，按 Enter 发送..."
      @keydown.enter.exact.prevent="handleSend"
      :disabled="disabled"
      rows="1"
    />
    <button class="btn btn-primary send-btn" @click="handleSend" :disabled="disabled || !input.trim()">
      <AppIcon name="send" :size="18" />
    </button>
  </div>
</template>

<style scoped>
.chat-input {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  background: var(--color-surface);
  border-top: 1px solid var(--color-border);
}

.input-area {
  flex: 1;
  padding: 10px 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  font-size: var(--text-base);
  resize: none;
  background: var(--color-bg);
  color: var(--color-text);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
  max-height: 120px;
}

.input-area:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--color-primary-ring);
}

.input-area::placeholder {
  color: var(--color-text-muted);
}

.send-btn {
  width: 40px;
  height: 40px;
  padding: 0;
  border-radius: var(--radius-full);
  flex-shrink: 0;
}

.send-icon {
  font-size: 1rem;
}

@media (max-width: 767px) {
  .chat-input {
    padding: var(--space-3);
  }
}
</style>

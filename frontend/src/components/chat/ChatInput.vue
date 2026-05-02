<script setup>
import { ref } from 'vue'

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
      placeholder="输入您的问题..."
      @keydown.enter.exact.prevent="handleSend"
      :disabled="disabled"
      rows="1"
    />
    <button class="send-btn" @click="handleSend" :disabled="disabled || !input.trim()">发送</button>
  </div>
</template>

<style scoped>
.chat-input {
  display: flex;
  gap: 10px;
  padding: 16px;
  background: var(--bg-card);
  border-top: 1px solid var(--border);
  border-radius: 0 0 var(--radius) var(--radius);
}
.input-area {
  flex: 1;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 15px;
  resize: none;
  outline: none;
  background: var(--bg);
  color: var(--text);
}
.input-area:focus {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.send-btn {
  padding: 10px 20px;
  background: var(--primary);
  color: #fff;
  border: none;
  border-radius: var(--radius);
  font-size: 14px;
  font-weight: 500;
  transition: background 0.15s;
}
.send-btn:hover:not(:disabled) {
  background: var(--primary-dark);
}
.send-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>

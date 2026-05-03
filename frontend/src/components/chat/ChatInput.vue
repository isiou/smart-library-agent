<script setup>
import { ref, watch, nextTick } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['send'])

const input = ref('')
const textareaRef = ref(null)

const MAX_HEIGHT = 150

function autoResize() {
  const el = textareaRef.value
  if (!el) return
  el.style.height = 'auto'
  const newH = Math.min(el.scrollHeight, MAX_HEIGHT)
  el.style.height = newH + 'px'
  // Only show scrollbar when content exceeds max height
  const overflowing = el.scrollHeight > MAX_HEIGHT
  el.style.overflowY = overflowing ? 'auto' : 'hidden'
  el.style.paddingRight = overflowing ? '12px' : ''
}

watch(input, () => nextTick(autoResize))

function handleSend() {
  const text = input.value.trim()
  if (!text || props.disabled) return
  emit('send', text)
  input.value = ''
  nextTick(autoResize)
}

function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    handleSend()
  }
}
</script>

<template>
  <div class="chat-input">
    <textarea
      ref="textareaRef"
      v-model="input"
      class="input-area"
      rows="1"
      placeholder="输入消息 (Enter 发送, Shift+Enter 换行)"
      :disabled="disabled"
      @keydown="onKeydown"
    />
    <button
      class="send-btn"
      :disabled="disabled || !input.trim()"
      @click="handleSend"
      :title="disabled ? '请稍候' : '发送'"
    >
      <AppIcon name="send" :size="18" />
    </button>
  </div>
</template>

<style scoped>
.chat-input {
  display: flex;
  align-items: flex-end;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--color-surface);
  border-top: 1px solid var(--color-border-light, var(--color-border));
  flex-shrink: 0;
}

.input-area {
  flex: 1;
  padding: 10px 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  font-size: var(--text-base);
  font-family: inherit;
  line-height: 1.5;
  resize: none;
  overflow-y: hidden;
  min-height: 42px;
  max-height: 150px;
  scrollbar-width: thin;
  scrollbar-color: var(--color-border) transparent;
  background: var(--color-bg);
  color: var(--color-text);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.input-area:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}

.input-area:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.send-btn {
  width: 42px;
  height: 42px;
  border-radius: var(--radius-full);
  border: none;
  background: var(--color-primary);
  color: #fff;
  cursor: pointer;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all var(--transition-fast);
}

.send-btn:hover:not(:disabled) {
  transform: scale(1.06);
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.35);
}

.send-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}

@media (max-width: 767px) {
  .chat-input {
    padding: var(--space-2) var(--space-3);
  }
}
</style>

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
    <div class="input-wrap">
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
        :title="disabled ? '请稍候' : '发送'"
        @click="handleSend"
      >
        <AppIcon name="send" :size="18" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.chat-input {
  padding: var(--space-3) var(--space-4) var(--space-4);
  background: var(--color-surface);
  flex-shrink: 0;
}

.input-wrap {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  border-radius: 14px;
  padding: 4px;
  transition:
    border-color 0.2s,
    box-shadow 0.2s;
}
.input-wrap:focus-within {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}

.input-area {
  flex: 1;
  padding: 8px 12px;
  border: none;
  border-radius: 10px;
  font-size: var(--text-base);
  font-family: inherit;
  line-height: 1.5;
  resize: none;
  overflow-y: hidden;
  min-height: 40px;
  max-height: 150px;
  scrollbar-width: thin;
  background: transparent;
  color: var(--color-text);
}
.input-area:focus {
  outline: none;
}
.input-area:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.input-area::placeholder {
  color: var(--color-text-muted);
  opacity: 0.6;
}

.send-btn {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  border: none;
  background: var(--color-primary);
  color: #fff;
  cursor: pointer;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
  margin-bottom: 1px;
}
.send-btn:hover:not(:disabled) {
  background: var(--color-primary-hover);
  transform: scale(1.05);
}
.send-btn:active:not(:disabled) {
  transform: scale(0.95);
}
.send-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
  transform: none;
}

@media (max-width: 767px) {
  .chat-input {
    padding: var(--space-2) var(--space-3) var(--space-3);
  }
}
</style>

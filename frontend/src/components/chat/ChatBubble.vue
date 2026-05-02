<script setup>
import StreamingText from './StreamingText.vue'
import ToolCallCard from './ToolCallCard.vue'

defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
})
</script>

<template>
  <div class="chat-bubble" :class="message.role">
    <div class="bubble-avatar">
      {{ message.role === 'user' ? '👤' : '🤖' }}
    </div>
    <div class="bubble-content">
      <div v-if="toolCalls.length > 0" class="tool-calls-container">
        <ToolCallCard
          v-for="(tc, idx) in toolCalls"
          :key="idx"
          :tool-name="tc.tool"
          :result="tc.status === 'running' ? '执行中...' : tc.content"
          :running="tc.status === 'running'"
        />
      </div>
      <div v-if="!isStreaming && message.content" class="bubble-text">
        {{ message.content }}
      </div>
      <div v-if="isStreaming && streamText" class="bubble-text streaming">
        <StreamingText :text="streamText" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat-bubble {
  display: flex;
  gap: 10px;
  padding: 12px 0;
}
.chat-bubble.user {
  flex-direction: row-reverse;
}
.bubble-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  flex-shrink: 0;
  background: var(--bg);
}
.chat-bubble.user .bubble-avatar {
  background: var(--primary);
}
.bubble-content {
  max-width: 75%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tool-calls-container {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.bubble-text {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 15px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.chat-bubble.user .bubble-text {
  background: var(--primary);
  color: #fff;
  border-bottom-right-radius: 4px;
}
.chat-bubble.assistant .bubble-text {
  background: var(--bg);
  border-bottom-left-radius: 4px;
}
.bubble-text.streaming {
  background: var(--bg);
  border-bottom-left-radius: 4px;
}
</style>

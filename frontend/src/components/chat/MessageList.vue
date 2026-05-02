<script setup>
import { ref, watch, nextTick } from 'vue'
import ChatBubble from './ChatBubble.vue'

const props = defineProps({
  messages: { type: Array, default: () => [] },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
})

const listRef = ref(null)

watch(
  () => [props.messages.length, props.streamText],
  async () => {
    await nextTick()
    if (listRef.value) {
      listRef.value.scrollTop = listRef.value.scrollHeight
    }
  },
  { deep: true },
)
</script>

<template>
  <div class="message-list" ref="listRef">
    <div v-if="messages.length === 0 && !isStreaming" class="empty-hint">
      <p>👋 你好！我是 AI 图书馆管理员。</p>
      <p>可以问我关于图书、规章制度、馆藏位置等问题。</p>
    </div>

    <ChatBubble v-for="(msg, idx) in messages" :key="idx" :message="msg" />

    <div v-if="isStreaming" class="streaming-row">
      <ChatBubble
        :message="{ role: 'assistant', content: '' }"
        :is-streaming="true"
        :stream-text="streamText"
        :tool-calls="toolCalls"
      />
    </div>
  </div>
</template>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 16px 0;
}
.empty-hint {
  text-align: center;
  color: var(--text-light);
  padding: 40px 20px;
  font-size: 15px;
}
.empty-hint p {
  margin-bottom: 6px;
}
</style>

<script setup>
import { ref, watch, nextTick, onMounted, onUnmounted } from 'vue'
import ChatBubble from './ChatBubble.vue'
import AppIcon from '../common/AppIcon.vue'

defineEmits(['send'])

const props = defineProps({
  messages: { type: Array, default: () => [] },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  currentStep: { type: Object, default: null },
})

const listRef = ref(null)

const showLoading = () => props.isStreaming && !props.streamText && props.toolCalls.length === 0

// User intent: true = follow stream, false = user scrolled up to read
const followStream = ref(true)

function onScroll() {
  const el = listRef.value
  if (!el) return
  const dist = el.scrollHeight - el.scrollTop - el.clientHeight
  followStream.value = dist < 80
}

let rafId = null
function scrollToBottom(force = false) {
  cancelAnimationFrame(rafId)
  rafId = requestAnimationFrame(() => {
    rafId = null
    const el = listRef.value
    if (!el) return
    if (force || followStream.value) {
      el.scrollTop = el.scrollHeight
    }
  })
}

// Messages change: force for user messages + session switch;
// respect followStream for assistant response appended
watch(
  () => props.messages,
  (newMsgs, oldMsgs) => {
    if (newMsgs !== oldMsgs) {
      // Session switch (new array reference)
      nextTick(() => scrollToBottom(true))
      return
    }
    // Message pushed
    const last = newMsgs[newMsgs.length - 1]
    const force = last?.role === 'user'
    nextTick(() => scrollToBottom(force))
  },
  { deep: true },
)

// Single watcher: follow streaming content (text, tool calls, steps)
watch(
  () => [props.streamText, props.toolCalls, props.currentStep],
  () => {
    if (followStream.value) scrollToBottom(false)
  },
  { deep: true },
)

onMounted(() => {
  if (props.messages.length > 0) {
    nextTick(() => scrollToBottom(true))
  }
})

onUnmounted(() => {
  cancelAnimationFrame(rafId)
})
</script>

<template>
  <div class="message-list" ref="listRef" @scroll="onScroll">
    <div v-if="messages.length === 0 && !isStreaming" class="welcome">
      <AppIcon name="building" :size="40" class="welcome-icon" />
      <h2>AI 图书馆助手</h2>
      <p>可以问我关于图书检索、馆藏位置、规章制度、借阅推荐等问题</p>
      <div class="welcome-hints">
        <span>试试问：</span>
        <button class="hint-chip" @click="$emit('send', '三体小说第二部在哪里')">"三体第二部在哪里"</button>
        <button class="hint-chip" @click="$emit('send', '推荐一些小说')">"推荐一些小说"</button>
        <button class="hint-chip" @click="$emit('send', '最近有什么活动')">"最近有什么活动"</button>
        <button class="hint-chip" @click="$emit('send', '图书馆开放时间')">"图书馆开放时间"</button>
        <button class="hint-chip" @click="$emit('send', '2026年有什么新书')">"2026年有什么新书"</button>
      </div>
    </div>

    <ChatBubble v-for="(msg, idx) in messages" :key="msg.id || idx" :message="msg" />

    <!-- Loading animation: streaming but no data yet -->
    <div v-if="showLoading()" class="loading-row">
      <div class="loading-avatar">
        <AppIcon name="bot" :size="18" />
      </div>
      <div class="loading-dots"><span></span><span></span><span></span></div>
    </div>

    <div v-if="isStreaming && !showLoading()" class="streaming-row">
      <ChatBubble
        :message="{ role: 'assistant', content: '' }"
        :is-streaming="true"
        :stream-text="streamText"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :current-step="currentStep"
      />
    </div>
  </div>
</template>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4) var(--space-5);
}

/* Loading animation */
.loading-row {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeIn var(--transition-normal) ease;
}

.loading-avatar {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-full);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-muted);
}

.loading-dots {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 10px 16px;
  background: var(--color-bg);
  border-radius: var(--radius-lg);
  border-bottom-left-radius: var(--radius-sm);
}

.loading-dots span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-primary);
  animation: dotWave 1.2s ease-in-out infinite both;
}

.loading-dots span:nth-child(1) {
  animation-delay: -0.3s;
}
.loading-dots span:nth-child(2) {
  animation-delay: -0.15s;
}
.loading-dots span:nth-child(3) {
  animation-delay: 0s;
}

@keyframes dotWave {
  0%,
  60%,
  100% {
    transform: translateY(0);
    opacity: 0.4;
  }
  30% {
    transform: translateY(-6px);
    opacity: 1;
  }
}

.welcome {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: var(--space-12) var(--space-4);
  height: 100%;
}

.welcome-icon {
  color: var(--color-primary);
  margin-bottom: var(--space-4);
}

.welcome h2 {
  font-size: var(--text-xl);
  font-weight: 600;
  color: var(--color-text);
  margin-bottom: var(--space-2);
}

.welcome p {
  color: var(--color-text-secondary);
  font-size: var(--text-base);
  margin-bottom: var(--space-6);
}

.welcome-hints {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.hint-chip {
  padding: 6px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.hint-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-light);
}

@media (max-width: 767px) {
  .message-list {
    padding: var(--space-3);
  }
  .welcome h2 {
    font-size: var(--text-lg);
  }
}
</style>

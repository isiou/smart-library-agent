<script setup>
import { ref, watch, nextTick, onMounted, onUnmounted, computed } from 'vue'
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
      el.scroll({ top: el.scrollHeight, behavior: force ? 'instant' : 'smooth' })
    }
  })
}

watch(
  () => props.messages,
  (newMsgs, oldMsgs) => {
    if (newMsgs !== oldMsgs) {
      nextTick(() => scrollToBottom(true))
      return
    }
    const last = newMsgs[newMsgs.length - 1]
    nextTick(() => scrollToBottom(last?.role === 'user'))
  },
  { deep: true },
)

watch(
  () => [props.streamText, props.toolCalls, props.currentStep],
  () => {
    if (followStream.value) scrollToBottom(false)
  },
  { deep: true },
)

onMounted(() => {
  if (props.messages.length > 0) nextTick(() => scrollToBottom(true))
})

onUnmounted(() => {
  cancelAnimationFrame(rafId)
})

const exampleQueries = [
  { text: '三体小说第二部在哪里', short: '三体第二部在哪里' },
  { text: '推荐一些小说', short: '推荐一些小说' },
  { text: '最近有什么活动', short: '最近有什么活动' },
  { text: '图书馆开放时间', short: '图书馆开放时间' },
  { text: '2026年有什么新书', short: '2026年有什么新书' },
]
</script>

<template>
  <div ref="listRef" class="message-list" @scroll="onScroll">
    <!-- Welcome page -->
    <div v-if="messages.length === 0 && !isStreaming" class="welcome">
      <div class="welcome-graphic">
        <div class="welcome-icon-ring">
          <AppIcon name="building" :size="36" class="welcome-icon" />
        </div>
      </div>
      <h2>AI 图书馆助手</h2>
      <p class="welcome-desc">图书检索 · 馆藏位置 · 规章制度 · 借阅推荐</p>
      <div class="welcome-hints">
        <button v-for="q in exampleQueries" :key="q.text" class="hint-chip" @click="$emit('send', q.text)">
          {{ q.short }}
        </button>
      </div>
    </div>

    <div class="messages-scroll">
      <ChatBubble v-for="(msg, idx) in messages" :key="msg.id || idx" :message="msg" />

      <!-- Loading dots animation -->
      <div v-if="showLoading()" class="loading-row">
        <div class="loading-avatar">
          <AppIcon name="bot" :size="18" />
        </div>
        <div class="loading-dots"><span></span><span></span><span></span></div>
      </div>

      <!-- Streaming bubble -->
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

    <!-- Scroll-to-bottom button -->
    <button v-if="!followStream && messages.length > 0" class="scroll-down-btn" @click="scrollToBottom(true)">
      <svg
        width="14"
        height="14"
        viewBox="0 0 10 10"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        stroke-linecap="round"
      >
        <path d="M2 3.5l3 3 3-3" />
      </svg>
    </button>
  </div>
</template>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4) var(--space-5);
  position: relative;
  scroll-behavior: smooth;
}

/* Messages container */
.messages-scroll {
  display: flex;
  flex-direction: column;
}

/* ---- Welcome ---- */
.welcome {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: var(--space-12) var(--space-4);
  height: 100%;
  animation: welcomeFadeIn 0.4s ease;
}

@keyframes welcomeFadeIn {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.welcome-graphic {
  margin-bottom: var(--space-5);
}

.welcome-icon-ring {
  width: 72px;
  height: 72px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-primary-light);
  color: var(--color-primary);
  animation: ringFloat 3s ease-in-out infinite;
}

@keyframes ringFloat {
  0%,
  100% {
    transform: translateY(0);
    box-shadow: 0 4px 20px rgba(37, 99, 235, 0.1);
  }
  50% {
    transform: translateY(-6px);
    box-shadow: 0 8px 30px rgba(37, 99, 235, 0.2);
  }
}

.welcome h2 {
  font-size: var(--text-xl);
  font-weight: 700;
  color: var(--color-text);
  margin-bottom: var(--space-1);
}

.welcome-desc {
  color: var(--color-text-muted);
  font-size: var(--text-base);
  margin-bottom: var(--space-6);
}

.welcome-hints {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
}

.hint-chip {
  padding: 7px 16px;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: all 0.2s;
}
.hint-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-light);
  transform: translateY(-1px);
}

/* ---- Loading dots ---- */
.loading-row {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeIn 0.25s ease;
}

.loading-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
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
  gap: 5px;
  padding: 10px 18px;
  background: var(--color-bg);
  border-radius: 14px;
  border-bottom-left-radius: 4px;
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
    opacity: 0.35;
  }
  30% {
    transform: translateY(-7px);
    opacity: 1;
  }
}

/* ---- Scroll-to-bottom ---- */
.scroll-down-btn {
  position: absolute;
  bottom: 12px;
  left: 50%;
  transform: translateX(-50%);
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: var(--shadow-sm);
  transition: all 0.15s;
  z-index: 10;
}
.scroll-down-btn:hover {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-color: var(--color-primary);
}

@keyframes fadeIn {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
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

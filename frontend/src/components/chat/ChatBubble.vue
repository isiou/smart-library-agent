<script setup>
import { computed, ref } from 'vue'
import * as memoryApi from '../../api/memory'
import MarkdownContent from './MarkdownContent.vue'
import ToolCallCard from './ToolCallCard.vue'
import StepIndicator from './StepIndicator.vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  currentStep: { type: Object, default: null },
})

const isUser = computed(() => props.message.role === 'user')
const sources = computed(() => props.message.sources || props.ragSources)
const allToolCalls = computed(() =>
  props.toolCalls.length > 0 ? props.toolCalls : props.message.toolCalls || [],
)

const displayContent = computed(() => (props.isStreaming ? props.streamText : props.message.content))

const recommendedBooks = computed(() => {
  const books = []
  for (const tc of allToolCalls.value) {
    if (tc.tool === 'recommend_books' && tc.status !== 'running' && tc.content) {
      const matches = tc.content.matchAll(/《([^》]+)》/g)
      for (const m of matches) {
        if (!books.includes(m[1])) books.push(m[1])
      }
    }
  }
  return books
})

const feedbackGiven = ref({})
const showSources = ref(false)

async function handleFeedback(bookTitle, interested) {
  feedbackGiven.value[bookTitle] = interested
  try {
    await memoryApi.sendFeedback(bookTitle, interested)
  } catch {
    /* best-effort */
  }
}
</script>

<template>
  <div class="chat-bubble" :class="{ user: isUser }">
    <div class="bubble-avatar" :class="{ user: isUser }">
      <AppIcon v-if="isUser" name="user" :size="16" />
      <AppIcon v-else name="bot" :size="16" />
    </div>

    <div class="bubble-content">
      <StepIndicator v-if="!isUser && currentStep" :step="currentStep" />

      <div v-if="allToolCalls.length > 0" class="tool-calls-container">
        <ToolCallCard
          v-for="(tc, idx) in allToolCalls"
          :key="idx"
          :tool-name="tc.tool"
          :result="tc.status === 'running' ? '' : tc.content"
          :running="tc.status === 'running'"
        />
      </div>

      <div v-if="displayContent" class="bubble-text" :class="{ user: isUser }">
        <template v-if="isUser">{{ displayContent }}</template>
        <MarkdownContent v-else :text="displayContent" :is-streaming="isStreaming" />
      </div>

      <!-- Recommendation feedback -->
      <div v-if="!isUser && !isStreaming && recommendedBooks.length > 0" class="rec-feedback">
        <div class="rec-feedback-label">推荐反馈</div>
        <div class="rec-feedback-items">
          <div v-for="book in recommendedBooks" :key="book" class="rec-feedback-item">
            <span class="rec-book-title">《{{ book }}》</span>
            <div class="rec-feedback-actions">
              <button
                class="rec-btn"
                :class="{ active: feedbackGiven[book] === true }"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, true)"
              >
                <AppIcon name="thumbs-up" :size="12" />
                感兴趣
              </button>
              <button
                class="rec-btn"
                :class="{ active: feedbackGiven[book] === false }"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, false)"
              >
                <AppIcon name="thumbs-down" :size="12" />
                不感兴趣
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- RAG Sources -->
      <div v-if="!isUser && sources && sources.length > 0" class="sources-section">
        <button class="sources-toggle" @click="showSources = !showSources">
          <AppIcon name="file-text" :size="12" />
          <span>{{ sources.length }} 条参考来源</span>
          <span class="sources-arrow" :class="{ open: showSources }">
            <svg
              width="10"
              height="10"
              viewBox="0 0 10 10"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              stroke-linecap="round"
            >
              <path d="M2 3.5l3 3 3-3" />
            </svg>
          </span>
        </button>
        <div v-if="showSources" class="sources-list">
          <div v-for="(src, i) in sources" :key="i" class="source-chip">
            <span class="source-index">#{{ src.index || i + 1 }}</span>
            <span class="source-meta">
              <span v-if="src.category" class="source-cat">{{ src.category }}</span>
              <span v-if="src.source" class="source-src">{{ src.source }}</span>
            </span>
            <span class="source-score">{{ ((src.score || 0) * 100).toFixed(0) }}%</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat-bubble {
  display: flex;
  gap: 10px;
  padding: 6px 0;
  animation: bubbleIn 0.25s ease;
}
.chat-bubble.user {
  flex-direction: row-reverse;
}

@keyframes bubbleIn {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.bubble-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-muted);
}
.bubble-avatar.user {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-color: transparent;
}

.bubble-content {
  max-width: 72%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.tool-calls-container {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bubble-text {
  padding: 10px 16px;
  border-radius: 14px;
  font-size: var(--text-base);
  line-height: 1.65;
  background: var(--color-bg);
  color: var(--color-text);
  border-bottom-left-radius: 4px;
}
.bubble-text.user {
  background: var(--color-primary-light);
  color: var(--color-text);
  border-bottom-left-radius: 14px;
  border-bottom-right-radius: 4px;
}

/* Recommendation feedback */
.rec-feedback {
  padding: 8px 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 10px;
}
.rec-feedback-label {
  font-size: 0.7rem;
  font-weight: 600;
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  margin-bottom: 6px;
}
.rec-feedback-items {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.rec-feedback-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.rec-book-title {
  font-size: var(--text-sm);
  font-weight: 500;
}
.rec-feedback-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
.rec-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 6px;
  font-size: 0.7rem;
  border: 1px solid var(--color-border);
  background: transparent;
  cursor: pointer;
  transition: all 0.15s;
  color: var(--color-text-muted);
}
.rec-btn:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-light);
}
.rec-btn.active {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-light);
}
.rec-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

/* Sources */
.sources-section {
  margin-top: 2px;
}
.sources-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 20px;
  border: 1px solid var(--color-border);
  background: transparent;
  color: var(--color-text-muted);
  font-size: 0.7rem;
  cursor: pointer;
  transition: all 0.15s;
}
.sources-toggle:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}
.sources-arrow {
  display: flex;
  transition: transform 0.2s;
}
.sources-arrow.open {
  transform: rotate(180deg);
}
.sources-list {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 20px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  font-size: 0.7rem;
}
.source-index {
  font-weight: 600;
  color: var(--color-primary);
}
.source-meta {
  color: var(--color-text-muted);
}
.source-score {
  color: var(--color-success);
  font-weight: 500;
}

@media (max-width: 767px) {
  .bubble-content {
    max-width: 85%;
  }
}
</style>

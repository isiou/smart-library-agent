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
const expandedSource = ref(null)

// Backend `source` values are storage identifiers; show something readable.
const SOURCE_LABELS = {
  pdf: 'PDF 上传',
  wechat: '公众号文章',
  manual: '手工录入',
  chat: '对话记录',
  feedback: '推荐反馈',
  unknown: '未知来源',
}

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source
}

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
    <div class="bubble-avatar">
      <AppIcon v-if="isUser" name="user" :size="18" />
      <AppIcon v-else name="bot" :size="18" />
    </div>
    <div class="bubble-body">
      <StepIndicator v-if="!isUser && currentStep" :step="currentStep" />

      <div v-if="allToolCalls.length > 0" class="tool-calls-container">
        <ToolCallCard
          v-for="(tc, idx) in allToolCalls"
          :key="idx"
          :tool-name="tc.tool"
          :result="tc.status === 'running' ? '执行中...' : tc.content"
          :running="tc.status === 'running'"
        />
      </div>

      <div v-if="displayContent" class="bubble-text" :class="{ user: isUser }">
        <template v-if="isUser">{{ displayContent }}</template>
        <MarkdownContent v-else :text="displayContent" :is-streaming="isStreaming" />
      </div>

      <!-- Recommendation feedback -->
      <div v-if="!isUser && !isStreaming && recommendedBooks.length > 0" class="rec-feedback">
        <div class="rec-feedback-label">对这些推荐感兴趣吗？</div>
        <div class="rec-feedback-books">
          <div v-for="book in recommendedBooks" :key="book" class="rec-feedback-item">
            <span class="rec-book-title">《{{ book }}》</span>
            <div class="rec-feedback-actions">
              <button
                class="btn-feedback btn-interested"
                :class="{ active: feedbackGiven[book] === true }"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, true)"
              >
                感兴趣
              </button>
              <button
                class="btn-feedback btn-not-interested"
                :class="{ active: feedbackGiven[book] === false }"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, false)"
              >
                不感兴趣
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- RAG Source citations -->
      <div v-if="!isUser && sources && sources.length > 0" class="sources-section">
        <button class="sources-toggle" @click="expandedSource = expandedSource ? null : 'open'">
          <AppIcon name="file-text" :size="12" />
          <span>参考 {{ sources.length }} 条来源</span>
          <span class="sources-arrow">{{ expandedSource ? '▾' : '▸' }}</span>
        </button>
        <div v-if="expandedSource" class="sources-list">
          <div v-for="(src, i) in sources" :key="i" class="source-item">
            <span class="source-index">#{{ src.index || i + 1 }}</span>
            <span class="source-title">{{ src.title || src.category || '未命名条目' }}</span>
            <span class="source-meta">
              <span v-if="src.title && src.category" class="source-cat">{{ src.category }}</span>
              <span v-if="src.source" class="source-src">{{ sourceLabel(src.source) }}</span>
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
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeSlideIn 0.3s ease;
}
@keyframes fadeSlideIn {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.chat-bubble.user {
  flex-direction: row-reverse;
}

.bubble-avatar {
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

.chat-bubble.user .bubble-avatar {
  /* same as assistant */
}

.bubble-body {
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
  border-radius: var(--radius-lg);
  font-size: var(--text-base);
  line-height: 1.65;
  background: var(--color-bg);
  color: var(--color-text);
  border-bottom-left-radius: var(--radius-sm);
}

.bubble-text.user {
  border-bottom-left-radius: var(--radius-lg);
  border-bottom-right-radius: var(--radius-sm);
}

/* Recommendation feedback */
.rec-feedback {
  padding: 8px 14px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.rec-feedback-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--color-text-muted);
  margin-bottom: 6px;
}

.rec-feedback-books {
  display: flex;
  flex-direction: column;
  gap: 6px;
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
  gap: 6px;
  flex-shrink: 0;
}

.btn-feedback {
  padding: 3px 12px;
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  border: 1px solid var(--color-border);
  background: transparent;
  cursor: pointer;
  transition: all var(--transition-fast);
  color: var(--color-text-secondary);
}

.btn-feedback:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.btn-interested.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-color: var(--color-primary);
}
.btn-not-interested.active {
  background: var(--color-error-bg);
  color: var(--color-error);
  border-color: var(--color-error);
}
.btn-feedback:disabled {
  opacity: 0.5;
  cursor: default;
}

/* RAG Sources */
.sources-section {
  margin-top: 2px;
}

.sources-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: var(--radius-full);
  border: 1px solid var(--color-border);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.sources-toggle:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.sources-arrow {
  font-size: 10px;
}

.sources-list {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.source-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: var(--radius-full);
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  font-size: var(--text-xs);
}

.source-index {
  font-weight: 600;
  color: var(--color-primary);
}
.source-title {
  color: var(--color-text);
  max-width: 22ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-meta {
  color: var(--color-text-muted);
  display: inline-flex;
  gap: 6px;
}
.source-cat,
.source-src {
  opacity: 0.75;
}
.source-score {
  color: var(--color-success);
  font-weight: 500;
}

@media (max-width: 767px) {
  .bubble-body {
    max-width: 85%;
  }
}
</style>

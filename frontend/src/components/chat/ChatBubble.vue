<script setup>
import { computed, ref } from 'vue'
import * as memoryApi from '../../api/memory'
import MarkdownContent from './MarkdownContent.vue'
import ToolCallCard from './ToolCallCard.vue'
import StepIndicator from './StepIndicator.vue'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel, sourceLabel } from '../../utils/displayLabels'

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
  if (!allToolCalls.value.some((tc) => tc.tool === 'recommend_books') || !displayContent.value) return []
  const books = []
  const matches = displayContent.value.matchAll(/《([^》]+)》/g)
  for (const m of matches) {
    if (!books.includes(m[1])) books.push(m[1])
    if (books.length === 3) break
  }
  return books
})

const feedbackGiven = ref({})
const expandedSource = ref(null)

const COLLECTION_LABELS = {
  knowledge_entries: '知识库',
  regulations: '规章制度',
  special_collections: '特藏资料',
  latest_news: '图书馆最新消息',
}

function sourceLink(source) {
  if (source.collection === 'latest_news') {
    const newsId = Number(source.entry_id)
    return Number.isSafeInteger(newsId) && newsId > 0 ? `/sources/latest_news/${newsId}` : ''
  }
  const id = Number(source.entry_id)
  if (!Number.isSafeInteger(id) || id < 1) return ''
  if (!COLLECTION_LABELS[source.collection]) return ''
  return `/sources/${source.collection}/${id}`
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
      <StepIndicator v-if="!isUser && currentStep && allToolCalls.length === 0" :step="currentStep" />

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
          <RouterLink
            v-for="(src, i) in sources"
            :key="`${src.collection || ''}:${src.entry_id || src.title || i}`"
            :to="sourceLink(src) || '/chat'"
            class="source-item"
            :class="{ 'source-item-disabled': !sourceLink(src) }"
            :aria-disabled="!sourceLink(src)"
            @click="!sourceLink(src) && $event.preventDefault()"
          >
            <span class="source-title">{{ src.title || '查看来源资料' }}</span>
            <span class="source-meta">
              <span class="source-type">{{ COLLECTION_LABELS[src.collection] || '参考资料' }}</span>
              <span v-if="src.category" class="source-cat">{{ categoryLabel(src.category) }}</span>
              <span v-if="src.source" class="source-src">{{ sourceLabel(src.source) }}</span>
            </span>
            <AppIcon v-if="sourceLink(src)" name="arrow-left" :size="12" class="source-link-icon" />
          </RouterLink>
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
  width: min(88%, 960px);
  max-width: 960px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chat-bubble.user .bubble-body {
  width: fit-content;
  max-width: min(78%, 760px);
}

.tool-calls-container {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}

.bubble-text {
  width: fit-content;
  max-width: 100%;
  overflow-wrap: anywhere;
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
  display: flex;
  align-items: center;
  gap: 8px;
  width: fit-content;
  max-width: 100%;
  padding: 7px 10px;
  border-radius: var(--radius-md);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  font-size: var(--text-xs);
  color: var(--color-text);
  text-decoration: none;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.source-item[href]:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}
.source-item-disabled {
  cursor: default;
  pointer-events: none;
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
  flex-wrap: wrap;
}
.source-type { color: var(--color-primary); font-weight: 600; }
.source-cat,
.source-src {
  opacity: 0.75;
}
.source-link-icon { color: var(--color-primary); flex: 0 0 auto; transform: rotate(180deg); }
@media (max-width: 767px) {
  .bubble-body { width: 88%; }
  .chat-bubble.user .bubble-body { width: fit-content; max-width: 82%; }
}
</style>

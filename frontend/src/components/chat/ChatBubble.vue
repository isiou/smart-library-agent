<script setup>
import { computed, ref } from 'vue'
import * as memoryApi from '../../api/memory'
import MarkdownContent from './MarkdownContent.vue'
import ToolCallCard from './ToolCallCard.vue'
import StepIndicator from './StepIndicator.vue'
import ReasoningBlock from './ReasoningBlock.vue'
import ThinkingTimeline from './ThinkingTimeline.vue'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel, sourceLabel } from '../../utils/displayLabels'

const props = defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  currentStep: { type: Object, default: null },
  // 流式中的思考内容、时长与过程时间线；历史消息走 `message.reasoning`。
  streamReasoning: { type: String, default: '' },
  streamReasoningSeconds: { type: Number, default: null },
  streamSteps: { type: Array, default: () => [] },
})

const isUser = computed(() => props.message.role === 'user')
const sources = computed(() => props.message.sources || props.ragSources)
const internalSources = computed(() => (sources.value || []).filter((s) => s.collection !== 'web'))
const externalSources = computed(() => (sources.value || []).filter((s) => s.collection === 'web'))
const allToolCalls = computed(() =>
  props.toolCalls.length > 0 ? props.toolCalls : props.message.toolCalls || [],
)

const displayContent = computed(() => (props.isStreaming ? props.streamText : props.message.content))

/** 思考内容：流式中用实时值，历史消息用落库的值。 */
const reasoningText = computed(() =>
  isUser.value ? '' : props.isStreaming ? props.streamReasoning : props.message.reasoning || '',
)
const reasoningSeconds = computed(() =>
  props.isStreaming ? props.streamReasoningSeconds : (props.message.reasoning_seconds ?? null),
)
/** 还在思考 = 有思考内容但回答一个字都还没出。 */
const reasoningActive = computed(
  () => props.isStreaming && Boolean(reasoningText.value) && !displayContent.value,
)

/** 时间线只在**流式**且有步骤时用：历史消息没有保存步骤间的先后顺序。 */
const showTimeline = computed(() => !isUser.value && props.isStreaming && props.streamSteps.length > 0)
/** 时间线里还有工具在跑 —— 页眉要显示「正在检索」而不是「已思考」。 */
const hasRunningTool = computed(() =>
  props.streamSteps.some((s) => s.type === 'tool' && s.call?.status === 'running'),
)
/** 时间线已经含工具步骤，不能再渲染一遍工具卡片。 */
const showToolCards = computed(() => !showTimeline.value && allToolCalls.value.length > 0)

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
  web: '网络来源',
}

function externalUrl(source) {
  const url = String(source?.source_url || '').trim()
  return /^https?:\/\//i.test(url) ? url : ''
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
    /* 反馈失败不影响界面 */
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

      <!-- 思考过程放在工具卡片与回答**之前**：它就是先发生的，
           顺序反了会让「已思考」看起来像回答的补充说明。 -->
      <!-- 深度思考进行中：思考与工具调用排成一条时间线（见 ThinkingTimeline）。
           有它的时候就不再单独渲染工具卡片 —— 那些步骤已经在时间线里了。 -->
      <ThinkingTimeline
        v-if="showTimeline"
        :steps="streamSteps"
        :seconds="reasoningSeconds"
        :active="reasoningActive || hasRunningTool"
      />

      <ReasoningBlock
        v-else-if="!isUser && reasoningText"
        :text="reasoningText"
        :seconds="reasoningSeconds"
        :active="reasoningActive"
      />

      <div v-if="showToolCards" class="tool-calls-container">
        <ToolCallCard
          v-for="(tc, idx) in allToolCalls"
          :key="idx"
          :tool-name="tc.tool"
          :result="tc.status === 'running' ? '执行中...' : tc.content"
          :running="tc.status === 'running'"
        />
      </div>

      <!-- 附件卡片：这条消息带过的文件。
           只在用户气泡里出现，且**必须在文字之前** —— 用户扫一眼就知道这条提问
           是针对哪个文件问的，而不是先读完问题再回头看。 -->
      <div v-if="isUser && message.attachment_name" class="bubble-file">
        <span class="bubble-file-icon"><AppIcon name="file-text" :size="16" /></span>
        <span class="bubble-file-name" :title="message.attachment_name">{{ message.attachment_name }}</span>
      </div>

      <div v-if="displayContent" class="bubble-text" :class="{ user: isUser }">
        <template v-if="isUser">{{ displayContent }}</template>
        <MarkdownContent v-else :text="displayContent" :is-streaming="isStreaming" />
      </div>

      <!-- 推荐反馈 -->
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

      <!-- 引用来源：图书馆资料与网络来源分开，网络项明确标「外链」。 -->
      <div v-if="!isUser && sources && sources.length > 0" class="sources-section">
        <button class="sources-toggle" @click="expandedSource = expandedSource ? null : 'open'">
          <AppIcon name="file-text" :size="12" />
          <span>参考 {{ sources.length }} 条来源</span>
          <span v-if="externalSources.length" class="sources-external-count">
            外链 {{ externalSources.length }}
          </span>
          <span class="sources-arrow">{{ expandedSource ? '▾' : '▸' }}</span>
        </button>

        <div v-if="expandedSource" class="sources-list">
          <section v-if="internalSources.length" class="source-group">
            <p class="source-group-head">
              图书馆资料 <span>{{ internalSources.length }}</span>
            </p>
            <div class="source-group-items">
              <RouterLink
                v-for="(src, i) in internalSources"
                :key="`${src.collection || ''}:${src.entry_id || src.title || i}`"
                :to="sourceLink(src) || '/chat'"
                class="source-item"
                :class="{ 'source-item-disabled': !sourceLink(src) }"
                :aria-disabled="!sourceLink(src)"
                :title="src.title || undefined"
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
          </section>

          <section v-if="externalSources.length" class="source-group">
            <p class="source-group-head">
              网络来源 <span>{{ externalSources.length }}</span>
              <em>外链</em>
            </p>
            <div class="source-group-items">
              <template v-for="(src, i) in externalSources" :key="`${src.source_url || src.title || i}`">
                <a
                  v-if="externalUrl(src)"
                  :href="externalUrl(src)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="source-item source-item-external"
                  :title="src.title || undefined"
                >
                  <span class="source-title">{{ src.title || '查看网络来源' }}</span>
                  <span class="source-meta">
                    <span class="source-type">网络来源</span>
                    <span v-if="src.site_name" class="source-src">{{ src.site_name }}</span>
                    <span v-else-if="src.source" class="source-src">{{ sourceLabel(src.source) }}</span>
                    <span class="source-external-badge">
                      <AppIcon name="external-link" :size="11" />
                      外链
                    </span>
                  </span>
                  <AppIcon name="external-link" :size="12" class="source-link-icon" />
                </a>
                <span v-else class="source-item source-item-disabled" :title="src.title || undefined">
                  <span class="source-title">{{ src.title || '查看网络来源' }}</span>
                  <span class="source-meta">
                    <span class="source-type">网络来源</span>
                    <span class="source-src">链接不可用</span>
                  </span>
                </span>
              </template>
            </div>
          </section>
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
  background: var(--color-bg-subtle);
  border: 1px solid var(--color-border-light);
  color: var(--color-text-muted);
}

/* 助手气泡占满会话列（减去头像与间距），用户气泡按内容宽度右对齐。
   原先助手气泡是 `width: min(88%, 960px)`：列宽变窄时它仍按百分比算，
   在宽屏上则被 960px 截断并靠左，右侧留出一条空白。 */
.bubble-body {
  flex: 1;
  min-width: 0;
  max-width: 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chat-bubble.user .bubble-body {
  flex: 0 1 auto;
  width: fit-content;
  max-width: min(78%, 640px);
}

.tool-calls-container {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}

/* 助手消息是纯文本，用户消息才有气泡。
 *
 * 这是 DeepSeek 式的区分方式：靠「提问有盒子、回答是正文」把两者分开，
 * 而不是给两边各套一个几乎同色的盒子 —— 后者一旦页面底色和气泡底色撞上，
 * 整页就只剩一片没有层次的文字（这个 bug 真实发生过：页面用 `--color-bg`，
 * 而两边气泡也都用 `--color-bg`）。 */
.bubble-text {
  width: fit-content;
  max-width: 100%;
  overflow-wrap: anywhere;
  font-size: var(--text-base);
  line-height: 1.75;
  color: var(--color-text);
}

.chat-bubble.user .bubble-text {
  padding: 10px 16px;
  border-radius: var(--radius-lg);
  border-bottom-right-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
}

/* 附件卡片：和用户气泡同一侧、同一视觉语言 */
.bubble-file {
  display: flex;
  align-items: center;
  gap: 8px;
  width: fit-content;
  max-width: 100%;
  padding: 8px 12px;
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.bubble-file-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-primary);
  flex-shrink: 0;
}

.bubble-file-name {
  font-size: var(--text-sm);
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 推荐反馈 */
.rec-feedback {
  padding: 8px 14px;
  background: var(--color-bg-subtle);
  border: 1px solid transparent;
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

/* RAG 引用 */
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

.sources-external-count {
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-primary);
  font-size: 10px;
  line-height: 16px;
}

.sources-list {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.source-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.source-group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 600;
}

.source-group-head span {
  font-weight: 500;
  opacity: 0.7;
}

.source-group-head em {
  padding: 0 5px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-primary);
  font-size: 10px;
  font-style: normal;
  font-weight: 500;
}

.source-group-items {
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
  background: var(--color-bg-subtle);
  border: 1px solid transparent;
  font-size: var(--text-xs);
  color: var(--color-text);
  text-decoration: none;
  transition:
    border-color var(--transition-fast),
    background var(--transition-fast);
}
.source-item[href]:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}
.source-item-disabled {
  cursor: default;
  pointer-events: none;
}

/* 外链用虚线边框和「外链」徽章，和可站内打开的图书馆资料区分开 */
.source-item-external {
  border-style: dashed;
}

.source-external-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--color-primary);
  font-weight: 600;
}

.source-item-external .source-link-icon {
  transform: none;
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
.source-type {
  color: var(--color-primary);
  font-weight: 600;
}
.source-cat,
.source-src {
  opacity: 0.75;
}
.source-link-icon {
  color: var(--color-primary);
  flex: 0 0 auto;
  transform: rotate(180deg);
}
@media (max-width: 767px) {
  .bubble-body {
    width: 88%;
  }
  .chat-bubble.user .bubble-body {
    width: fit-content;
    max-width: 82%;
  }
}
</style>

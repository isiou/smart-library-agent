<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import * as memoryApi from '../../api/memory'
import MarkdownContent from './MarkdownContent.vue'
import ChatProcess from './ChatProcess.vue'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel, sourceLabel } from '../../utils/displayLabels'
import { safeExternalUrl } from '../../utils/url'
import { useSpeech } from '../../composables/useSpeech'

const props = defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  // 流式中的思考时长与过程时间线；历史消息走 `message.reasoning`。
  streamReasoningSeconds: { type: Number, default: null },
  streamSteps: { type: Array, default: () => [] },
})

const bubbleRootRef = ref(null)

const isUser = computed(() => props.message.role === 'user')
const sources = computed(() => props.message.sources || props.ragSources)
const internalSources = computed(() => (sources.value || []).filter((s) => s.collection !== 'web'))
const externalSources = computed(() => (sources.value || []).filter((s) => s.collection === 'web'))
const historyToolCalls = computed(() =>
  (props.message.tool_steps || []).map((s) => ({
    tool: s.tool,
    status: s.status,
    summary: s.summary,
  })),
)
const allToolCalls = computed(() => {
  if (props.toolCalls.length > 0) return props.toolCalls
  if (props.message.toolCalls) return props.message.toolCalls
  // 历史回放只有结构化 tool_steps；推荐反馈按钮也要能据此出现。
  return historyToolCalls.value
})

// 流式 token 可能每秒几十片；每片都跑一次 markdown-it 会让长回答明显卡顿。
// 最多每 40ms 重渲染一次，最终文本在流结束时由 message.content 接管。
const renderedStreamText = ref(props.streamText)
let streamTimer = null
watch(
  () => props.streamText,
  () => {
    if (!props.isStreaming) {
      renderedStreamText.value = props.streamText
      return
    }
    if (streamTimer) return
    streamTimer = setTimeout(() => {
      streamTimer = null
      renderedStreamText.value = props.streamText
    }, 40)
  },
)
onBeforeUnmount(() => clearTimeout(streamTimer))

const displayContent = computed(() => (props.isStreaming ? renderedStreamText.value : props.message.content))

/**
 * 过程步骤：流式用实时时间线（思考与工具按发生顺序交错）；历史回放没有保存步骤间的
 * 先后顺序，退回「思考正文 + 各工具调用」的形态。两者都归一化成 ChatProcess 认的形状。
 */
const processSteps = computed(() => {
  if (isUser.value) return []
  if (props.isStreaming) return props.streamSteps
  const out = []
  if (props.message.reasoning) out.push({ type: 'reasoning', text: props.message.reasoning })
  // 会话内消息带流式构建的 `toolCalls`；刷新后 API 返回的是结构化 `tool_steps`。
  const calls = props.message.toolCalls || historyToolCalls.value
  for (const call of calls) out.push({ type: 'tool', call })
  return out
})
/** 进行中：回答还没开始，或时间线里还有工具在跑。 */
const processActive = computed(() => {
  if (!props.isStreaming) return false
  if (!displayContent.value) return true
  return props.streamSteps.some((s) => s.type === 'tool' && s.call?.status === 'running')
})
const processSeconds = computed(() =>
  props.isStreaming ? props.streamReasoningSeconds : (props.message.reasoning_seconds ?? null),
)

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
// 参考来源默认收起，保持回答干净。正文里的 `[参考 N]` 角标被点中时才展开并滚到对应条目
// （见 onAnswerClick）—— 收起状态下列表没渲染，锚点无处可落，所以必须靠这个交互兜住。
const expandedSource = ref(null)

const COLLECTION_LABELS = {
  knowledge_entries: '知识库',
  regulations: '规章制度',
  special_collections: '特藏资料',
  latest_news: '图书馆最新消息',
  web: '网络来源',
}

function externalUrl(source) {
  return safeExternalUrl(source?.source_url)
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

/**
 * 来源列表里的出处标签；与集合类型同义时不再重复。
 * 「图书馆官网」已经由「图书馆最新消息」表达，特藏的 `source` 恒为同一句「特藏」。
 */
function originLabel(source) {
  if (source.collection === 'latest_news' || source.collection === 'special_collections') return ''
  return sourceLabel(source.source)
}

async function handleFeedback(bookTitle, interested) {
  feedbackGiven.value[bookTitle] = interested
  try {
    await memoryApi.sendFeedback(bookTitle, interested)
  } catch {
    /* 反馈失败不影响界面 */
  }
}

// 语音播报：浏览器原生 TTS，零密钥。按能力检测隐藏入口，不支持时不显示朗读按钮。
const { ttsSupported, speaking, speak, stopSpeaking } = useSpeech()

function toggleSpeak() {
  if (speaking.value) {
    stopSpeaking()
    return
  }
  speak(props.message.content || '')
}

/**
 * 正文里的 `[参考 N]` 角标渲染成 `href="#src-N"`。来源列表默认收起、锚点无处可落，
 * 所以点角标时先展开来源，再滚到对应条目。
 */
function onAnswerClick(event) {
  const link = event.target?.closest?.('a[href^="#src-"]')
  if (!link) return
  event.preventDefault()
  const id = link.getAttribute('href').slice(1)
  expandedSource.value = 'open'
  nextTick(() => {
    // 每条回答都从 src-1 起排，id 会重复；必须在当前气泡内找，不能全文档取首个。
    const target = bubbleRootRef.value?.querySelector(`#${id}`)
    target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}
</script>

<template>
  <div ref="bubbleRootRef" class="chat-bubble" :class="{ user: isUser }">
    <div class="bubble-avatar">
      <AppIcon v-if="isUser" name="user" :size="18" />
      <AppIcon v-else name="bot" :size="18" />
    </div>
    <div class="bubble-body">
      <!-- 过程（思考 + 工具）收敛成一条可折叠时间线，放在回答之前。默认收起成一行摘要，
           展开也只有「图标 + 动作 + 结果计数」，绝不渲染工具的原始返回（那是给模型的
           检索上下文，带 `[参考 N] (相关度)` 之类内部标记）。检索到的东西由下方「参考来源」承载。 -->
      <ChatProcess
        v-if="!isUser && processSteps.length"
        :steps="processSteps"
        :active="processActive"
        :seconds="processSeconds"
        :citation-count="sources ? sources.length : 0"
      />

      <!-- 附件卡片：这条消息带过的文件。
           只在用户气泡里出现，且必须在文字之前 —— 用户扫一眼就知道这条提问
           是针对哪个文件问的，而不是先读完问题再回头看。 -->
      <div v-if="isUser && message.attachment_name" class="bubble-file">
        <span class="bubble-file-icon"><AppIcon name="file-text" :size="16" /></span>
        <span class="bubble-file-name" :title="message.attachment_name">{{ message.attachment_name }}</span>
      </div>

      <div v-if="displayContent" class="bubble-text" @click="onAnswerClick">
        <template v-if="isUser">{{ displayContent }}</template>
        <MarkdownContent v-else :text="displayContent" :is-streaming="isStreaming" :citations="true" />
      </div>

      <!-- 播报这条回答：浏览器原生 TTS，不支持的浏览器隐藏入口。 -->
      <div v-if="!isUser && !isStreaming && ttsSupported && message.content" class="bubble-actions">
        <button
          class="action-btn"
          type="button"
          :class="{ playing: speaking }"
          :title="speaking ? '停止播报' : '朗读这条回答'"
          @click="toggleSpeak"
        >
          <AppIcon :name="speaking ? 'x' : 'volume-2'" :size="14" />
          <span>{{ speaking ? '停止播报' : '朗读' }}</span>
        </button>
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
                :id="`src-${src.index || i + 1}`"
                :key="`${src.collection || ''}:${src.entry_id || src.title || i}`"
                :to="sourceLink(src) || '/chat'"
                class="source-item"
                :class="{ 'source-item-disabled': !sourceLink(src) }"
                :aria-disabled="!sourceLink(src)"
                :title="src.title || undefined"
                @click="!sourceLink(src) && $event.preventDefault()"
              >
                <span class="source-index">{{ src.index || i + 1 }}</span>
                <span class="source-title">{{ src.title || '查看来源资料' }}</span>
                <span class="source-meta">
                  <span class="source-type">{{ COLLECTION_LABELS[src.collection] || '参考资料' }}</span>
                  <span v-if="src.category" class="source-cat">{{ categoryLabel(src.category) }}</span>
                  <span v-if="originLabel(src)" class="source-src">{{ originLabel(src) }}</span>
                </span>
                <AppIcon v-if="sourceLink(src)" name="arrow-left" :size="12" class="source-link-icon" />
              </RouterLink>
            </div>
          </section>

          <section v-if="externalSources.length" class="source-group">
            <p class="source-group-head">
              网络来源 <span>{{ externalSources.length }}</span>
            </p>
            <div class="source-group-items">
              <template v-for="(src, i) in externalSources" :key="`${src.source_url || src.title || i}`">
                <a
                  v-if="externalUrl(src)"
                  :id="`src-${src.index || i + 1}`"
                  :href="externalUrl(src)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="source-item source-item-external"
                  :title="src.title || undefined"
                >
                  <span class="source-index">{{ src.index || i + 1 }}</span>
                  <span class="source-title">{{ src.title || '查看网络来源' }}</span>
                  <span v-if="src.site_name" class="source-site">{{ src.site_name }}</span>
                  <AppIcon name="external-link" :size="12" class="source-link-icon" />
                </a>
                <span
                  v-else
                  :id="`src-${src.index || i + 1}`"
                  class="source-item source-item-disabled"
                  :title="src.title || undefined"
                >
                  <span class="source-index">{{ src.index || i + 1 }}</span>
                  <span class="source-title">{{ src.title || '查看网络来源' }}</span>
                  <span class="source-meta">链接不可用</span>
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
   用 `flex: 1` 而不是按百分比定宽：`width: min(88%, 960px)` 这类写法在列宽变窄时
   仍按百分比算，宽屏上又被 960px 截断并靠左，右侧留出一条空白。 */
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
  /* Shift+Enter 的换行是用户的排版意图，不能压成一段。 */
  white-space: pre-wrap;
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
  color: var(--color-primary-text);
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
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.btn-interested.active {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  border-color: var(--color-primary-text);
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
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.sources-arrow {
  font-size: 10px;
}

.sources-external-count {
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-primary-text);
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

.source-group-items {
  display: flex;
  flex-direction: column;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  overflow: hidden;
}

.source-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  font-size: var(--text-xs);
  color: var(--color-text);
  text-decoration: none;
  transition: background var(--transition-fast);
}
.source-item + .source-item {
  border-top: 1px solid var(--color-border-light);
}
.source-item[href]:hover {
  background: var(--color-primary-light);
}
.source-item-disabled {
  cursor: default;
  pointer-events: none;
  opacity: 0.6;
}

.source-item-external .source-link-icon {
  transform: none;
}

.source-index {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 18px;
  padding: 0;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: 11px;
  font-weight: 700;
}
.source-title {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-meta {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 45%;
  color: var(--color-text-muted);
  white-space: nowrap;
  overflow: hidden;
}
.source-meta > span + span::before {
  content: '·';
  margin-right: 5px;
  opacity: 0.55;
}
.source-site {
  flex: 0 0 auto;
  max-width: 45%;
  color: var(--color-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-type {
  color: var(--color-text-secondary);
  font-weight: 600;
}
.source-cat,
.source-src {
  opacity: 0.75;
}
.source-link-icon {
  color: var(--color-primary-text);
  flex: 0 0 auto;
  transform: rotate(180deg);
}

/* 窄屏优先保留标题：分类与出处让位，站点名截断显示 */
@media (max-width: 560px) {
  .source-cat,
  .source-src,
  .source-site {
    display: none;
  }
  .source-meta {
    max-width: none;
  }
}

/* 播报操作条：放在回答下方，小按钮、弱样式，不抢正文注意力 */
.bubble-actions {
  display: flex;
  margin-top: 2px;
}

.action-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.action-btn:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.action-btn.playing {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
  background: var(--color-primary-light);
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

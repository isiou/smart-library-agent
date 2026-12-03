<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import * as memoryApi from '../../api/memory'
import MarkdownContent from './MarkdownContent.vue'
import ChatProcess from './ChatProcess.vue'
import ChatAttachments from './ChatAttachments.vue'
import BookResultCards from './BookResultCards.vue'
import ChoiceFormCard from './ChoiceFormCard.vue'
import WebImageCards from './WebImageCards.vue'
import LibraryWorkflowCard from './LibraryWorkflowCard.vue'
import SvgPreviewCard from './SvgPreviewCard.vue'
import { useChatStore } from '../../stores/chat'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel, collectionLabel, sourceLabel } from '../../utils/displayLabels'
import { scrollBehavior } from '../../utils/motion'
import { safeExternalUrl } from '../../utils/url'
import { useSpeech } from '../../composables/useSpeech'

const props = defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  streamCards: { type: Array, default: null },
  // 流式中的思考时长与过程时间线；历史消息走 `message.reasoning`。
  streamReasoningSeconds: { type: Number, default: null },
  streamSteps: { type: Array, default: () => [] },
  /** 是否允许这张消息里的表单提交；只有最新一条非流式助手消息为 true。 */
  formActive: { type: Boolean, default: false },
})

const bubbleRootRef = ref(null)
const chatStore = useChatStore()

const isUser = computed(() => props.message.role === 'user')
const sources = computed(() => props.message.sources || props.ragSources)

/** 新消息带结构化附件列表；旧消息只有 `attachment_name`，退回单文件卡片。 */
const attachments = computed(() => {
  if (Array.isArray(props.message.attachments) && props.message.attachments.length) {
    // 旧消息的附件摘要可能没有 `downloadable`；服务端消息只要有 id 就能取原件。
    return props.message.attachments.map((item) => ({
      ...item,
      downloadable: item.downloadable !== false && Boolean(item.id),
    }))
  }
  if (!props.message.attachment_name) return []
  return [
    {
      id: null,
      name: props.message.attachment_name,
      mime: '',
      size: 0,
      kind: '',
      downloadable: false,
    },
  ]
})
// 新消息带结构化卡片；流式中用 store 的实时卡片，历史消息来自 API 的 `cards`。
const cards = computed(() => props.message.cards || props.streamCards || [])
const hasCards = computed(() => cards.value.some((card) => card?.items?.length > 0))
const formCards = computed(() =>
  (cards.value || []).filter((card) => card?.kind === 'form' && card.items?.[0]).map((card) => card.items[0]),
)
const formBusy = ref(false)
const formError = ref('')
const submittedFormIds = ref(new Set())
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

// 图片已由模型用同源地址写进正文时，不再在卡片画廊重复展示。
const webImageCards = computed(() =>
  (cards.value || [])
    .filter((card) => card?.kind === 'web_images' && card.items?.length)
    .map((card) => ({
      ...card,
      items: card.items.filter((item) => !item.path || !displayContent.value.includes(item.path)),
    }))
    .filter((card) => card.items.length),
)

const BOOK_TOOL_NAMES = new Set([
  'search_books',
  'recommend_books',
  'get_book_detail',
  'get_book_location',
  'get_book_highlights',
  // 历史消息仍可能记录旧工具名，保留兼容（search_books_online 曾是书目类工具，
  // 改名 search_web 后已是通用联网搜索，不再参与失败书目步骤的补足抑制）
  'get_popular_books',
  'search_books_online',
])
const FAILED_SUMMARY_RE = /^(在线目录|本次未能完成)/
const EMPTY_SUMMARY_RE = /^(没有找到匹配内容|未找到|没有找到|暂时没有|暂未|未发现|目前没有)/

function isFailedBookCall(call) {
  return (
    BOOK_TOOL_NAMES.has(call?.tool) &&
    (call?.status === 'failed' || FAILED_SUMMARY_RE.test(call?.summary || ''))
  )
}

function isSuccessfulBookCall(call) {
  if (!BOOK_TOOL_NAMES.has(call?.tool) || call?.status === 'failed' || call?.status === 'running') {
    return false
  }
  const summary = call?.summary || ''
  return !FAILED_SUMMARY_RE.test(summary) && !EMPTY_SUMMARY_RE.test(summary)
}

/**
 * 同一轮里失败的书目工具若已被后续成功的书目工具补足，就不再出现在过程时间线里。
 * 失败的尝试仍保留在数据库和 tool_steps 中供审计，只是不把“失败”和最终结果并排展示。
 */
function dropCompensatedBookFailures(steps) {
  if (!steps.some((step) => step.type === 'tool' && isSuccessfulBookCall(step.call))) return steps
  return steps.filter((step) => !(step.type === 'tool' && isFailedBookCall(step.call)))
}

/**
 * 过程步骤：流式用实时时间线；历史回放优先用落库的 `process_steps`，保留
 * “思考—工具—再思考”的原始交错位置。旧消息没有该字段时退回聚合形态。
 */
const processSteps = computed(() => {
  if (isUser.value) return []
  if (props.isStreaming) return dropCompensatedBookFailures(props.streamSteps)
  const stored = props.message.process_steps
  if (Array.isArray(stored) && stored.length) return dropCompensatedBookFailures(stored)
  const out = []
  if (props.message.reasoning) out.push({ type: 'reasoning', text: props.message.reasoning })
  // 旧消息只有聚合的 reasoning + tool_steps，无法恢复交错位置，只能工具排在末尾。
  const calls = props.message.toolCalls || historyToolCalls.value
  for (const call of calls) out.push({ type: 'tool', call })
  return dropCompensatedBookFailures(out)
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

/**
 * 时间线的手动展开态（true / false / null，null 跟随自动层）：
 * 流式中读写 store 的流状态（消息对象还不存在），done 后随消息对象落位，
 * 组件重挂时从同一字段恢复 —— 手动展开不会被回答完成的瞬间收掉。
 * 字段是纯本地 UI 状态，不进任何保存 payload。
 */
const processManualOpen = computed({
  get() {
    if (props.isStreaming) return chatStore.streamToolStepsOpen
    return props.message.toolStepsOpen ?? null
  },
  set(value) {
    if (props.isStreaming) chatStore.setStreamToolStepsOpen(value)
    else props.message.toolStepsOpen = value
  },
})

const recommendedBooks = computed(() => {
  // 有结构化卡片时反馈在卡片内，正文书名解析只服务没有 `cards` 的旧消息。
  if (hasCards.value) return []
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
const feedbackError = ref('')
// 参考来源默认收起，保持回答干净。正文里的 `[参考 N]` 角标被点中时才展开并滚到对应条目
// （见 onAnswerClick）—— 收起状态下列表没渲染，锚点无处可落，所以必须靠这个交互兜住。
const expandedSource = ref(null)

const INTERNAL_SOURCE_COLLECTIONS = new Set(['knowledge_entries', 'regulations', 'special_collections'])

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
  if (!INTERNAL_SOURCE_COLLECTIONS.has(source.collection)) return ''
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
  feedbackError.value = ''
  feedbackGiven.value[bookTitle] = interested
  try {
    await memoryApi.sendFeedback(bookTitle, interested)
  } catch {
    // 提交失败时回滚，不能让按钮停在「已反馈」而库里没有记录。
    delete feedbackGiven.value[bookTitle]
    feedbackError.value = '反馈未提交，请稍后重试'
  }
}

async function submitForm(card, message) {
  if (formBusy.value || !props.formActive) return
  formBusy.value = true
  formError.value = ''
  try {
    const result = await chatStore.sendMessage(message)
    if (result === false) {
      formError.value = '发送失败，请稍后重试'
      return
    }
    const next = new Set(submittedFormIds.value)
    next.add(card.id)
    submittedFormIds.value = next
  } finally {
    formBusy.value = false
  }
}

// 语音播报：引擎由 /speech/capabilities 决定 —— deepseek 时流式合成，否则浏览器原生 TTS。
// 按能力检测隐藏入口，两条路径都不支持时不显示朗读按钮。
const { ttsSupported, speaking, speak, stopSpeaking } = useSpeech()

function toggleSpeak() {
  if (speaking.value) {
    stopSpeaking()
    return
  }
  speak(props.message.content || '')
}

/** 站点图标只放行 http(s) 外链，与相邻来源链接同一套过滤。 */
function iconUrl(source) {
  return safeExternalUrl(source?.site_icon)
}

// 坏图按 URL 记录：重渲染后同一个失效图标不会再挂回 `img`，避免破图闪烁。
const failedIcons = ref(new Set())

/** 站点图标加载失败时隐藏，避免破图。 */
function hideSourceIcon(source) {
  // 存进集合的必须是 `iconUrl` 的返回值：浏览器把 `src` 归一化成绝对地址后，
  // `event.target.src` 与原始值不再相等，按它记录会让 v-if 永远不命中。
  failedIcons.value.add(iconUrl(source))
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
    target?.scrollIntoView({ behavior: scrollBehavior(), block: 'center' })
  })
}
</script>

<template>
  <div ref="bubbleRootRef" class="chat-bubble" :class="{ user: isUser }">
    <div class="bubble-body">
      <!-- 过程（思考 + 工具）收敛成一条可折叠时间线，放在回答之前。默认收起成一行摘要，
           展开也只有「图标 + 动作 + 结果计数」，绝不渲染工具的原始返回（那是给模型的
           检索上下文，带 `[参考 N] (相关度)` 之类内部标记）。检索到的东西由下方「参考来源」承载。 -->
      <ChatProcess
        v-if="!isUser && processSteps.length"
        :steps="processSteps"
        :active="processActive"
        :auto-open="isStreaming"
        v-model:manual-open="processManualOpen"
        :seconds="processSeconds"
        :citation-count="sources ? sources.length : 0"
      />

      <!-- 附件卡片：这条消息带过的文件。
           只在用户气泡里出现，且必须在文字之前 —— 用户扫一眼就知道这条提问
           是针对哪个文件问的，而不是先读完问题再回头看。 -->
      <ChatAttachments v-if="isUser && attachments.length" :attachments="attachments" />

      <div v-if="displayContent" class="bubble-text" @click="onAnswerClick">
        <template v-if="isUser">{{ displayContent }}</template>
        <MarkdownContent
          v-else
          :text="displayContent"
          :is-streaming="isStreaming"
          :citations="true"
          :citation-count="sources ? sources.length : 0"
        />
      </div>

      <!-- 需求确认表单：由工具发布，提交后组织成一条普通用户消息继续对话。
           它就是本轮的终点，立即展示；其余工具卡片等回答结束才渲染。 -->
      <ChoiceFormCard
        v-for="card in formCards"
        :key="card.id"
        :card="card"
        :active="formActive && !submittedFormIds.has(card.id)"
        :busy="formBusy"
        :error="formError"
        @submit="submitForm(card, $event)"
      />

      <!-- 工具卡片（网页图片、流程卡、书目卡）在正文回答结束前不渲染：
           思考或调用工具阶段就把卡片挂出来，会把未完成的回答提前剧透，
           也让版面在流式过程中反复跳动。`cards` 帧照常先到，只是等 `done` 后再显示。 -->
      <!-- 网页图片：缓存失败或未被正文引用时仍以画廊兜底展示。 -->
      <WebImageCards v-if="!isUser && !isStreaming && webImageCards.length" :cards="webImageCards" />

      <LibraryWorkflowCard v-if="!isUser && !isStreaming && hasCards" :cards="cards" />
      <SvgPreviewCard v-if="!isUser && !isStreaming && hasCards" :cards="cards" />

      <!-- 书目卡片：字段来自工具发布的结构化结果，推荐反馈内嵌在每条书目里。
           旧消息没有 `cards` 时退回下方按正文书名解析的反馈块。 -->
      <BookResultCards v-if="!isUser && !isStreaming && hasCards" :cards="cards" />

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

      <!-- 旧消息的推荐反馈：没有结构化卡片时从正文书名解析。 -->
      <div v-if="!isUser && !isStreaming && !hasCards && recommendedBooks.length > 0" class="rec-feedback">
        <div class="rec-feedback-label">对这些推荐感兴趣吗？</div>
        <div class="rec-feedback-books">
          <div v-for="book in recommendedBooks" :key="book" class="rec-feedback-item">
            <span class="rec-book-title">《{{ book }}》</span>
            <span v-if="feedbackGiven[book] !== undefined" class="feedback-done" role="status">
              <AppIcon name="check" :size="12" />
              已记录 · {{ feedbackGiven[book] ? '感兴趣' : '不感兴趣' }}
            </span>
            <div v-else class="rec-feedback-actions">
              <button
                class="btn-feedback btn-interested"
                type="button"
                :class="{ active: feedbackGiven[book] === true }"
                :aria-pressed="feedbackGiven[book] === true"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, true)"
              >
                感兴趣
              </button>
              <button
                class="btn-feedback btn-not-interested"
                type="button"
                :class="{ active: feedbackGiven[book] === false }"
                :aria-pressed="feedbackGiven[book] === false"
                :disabled="feedbackGiven[book] !== undefined"
                @click="handleFeedback(book, false)"
              >
                不感兴趣
              </button>
            </div>
          </div>
        </div>
        <p v-if="feedbackError" class="feedback-error" role="alert">{{ feedbackError }}</p>
      </div>

      <!-- 引用来源：图书馆资料与网络来源分开，网络项明确标「外链」。 -->
      <div v-if="!isUser && sources && sources.length > 0" class="sources-section">
        <button
          class="sources-toggle"
          type="button"
          :aria-expanded="!!expandedSource"
          @click="expandedSource = expandedSource ? null : 'open'"
        >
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
              <component
                :is="sourceLink(src) ? RouterLink : 'span'"
                v-for="(src, i) in internalSources"
                :id="`src-${src.index || i + 1}`"
                :key="`${src.collection || ''}:${src.entry_id || src.title || i}`"
                :to="sourceLink(src) || undefined"
                class="source-item"
                :class="{ 'source-item-disabled': !sourceLink(src) }"
                :aria-disabled="!sourceLink(src)"
                :title="src.title || undefined"
              >
                <span class="source-index">{{ src.index || i + 1 }}</span>
                <span class="source-title">{{ src.title || '查看来源资料' }}</span>
                <span class="source-meta">
                  <span class="source-type">{{ collectionLabel(src.collection) }}</span>
                  <span v-if="src.category" class="source-cat">{{ categoryLabel(src.category) }}</span>
                  <span v-if="originLabel(src)" class="source-src">{{ originLabel(src) }}</span>
                </span>
                <AppIcon v-if="sourceLink(src)" name="arrow-left" :size="12" class="source-link-icon" />
              </component>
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
                  <img
                    v-if="iconUrl(src) && !failedIcons.has(iconUrl(src))"
                    :src="iconUrl(src)"
                    class="source-icon"
                    alt=""
                    loading="lazy"
                    @error="hideSourceIcon(src)"
                  />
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
  animation: bubbleIn 180ms ease both;
}
/* 流式结束后最终消息会重新挂载；大幅位移动画会让人误以为答案“跳了一下”。
   只保留轻微淡入，长回答不会产生整块上移的观感。 */
@keyframes bubbleIn {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.chat-bubble.user {
  flex-direction: row-reverse;
}

/* 助手消息占满会话列，用户气泡按内容宽度右对齐。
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
  align-items: flex-end;
  gap: var(--space-2);
}

/* 助手消息是纯文本，用户消息才有气泡。
 *
 * 区分靠「提问是浅蓝气泡、回答是白色工作区上的正文」：浅蓝气泡 + 白底 + 无框文字
 * 是整套设计的唯一分层方式。两边都套盒子的做法一旦底色接近，整页就只剩一片
 * 没有层次的文字（这个 bug 真实发生过：页面与两侧气泡都用 `--color-bg`）。 */
.bubble-text {
  width: fit-content;
  max-width: 100%;
  overflow-wrap: anywhere;
  font-size: var(--text-body-md);
  line-height: 1.75;
  color: var(--color-text);
}

.chat-bubble.user .bubble-text {
  padding: 10px 16px;
  border: 0;
  border-radius: var(--radius-lg);
  background: var(--color-primary-light);
  /* Shift+Enter 的换行是用户的排版意图，不能压成一段。 */
  white-space: pre-wrap;
}

/* 推荐反馈 */
.rec-feedback {
  padding: 10px 12px;
  background: var(--color-bg-subtle);
  border: 1px solid transparent;
  border-radius: var(--radius-lg);
}

.rec-feedback .btn-feedback,
.rec-feedback .feedback-done {
  background: var(--color-surface);
}

.feedback-error {
  margin: 6px 0 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

.rec-feedback-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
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
  gap: var(--space-2);
}

.rec-book-title {
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.rec-feedback-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}

.btn-feedback {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  height: 24px;
  padding: 0 9px;
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  border: 1px solid transparent;
  background: var(--color-bg-subtle);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
  color: var(--color-text-muted);
}

.btn-feedback:hover:not(:disabled) {
  border-color: var(--color-primary-text);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

.btn-interested.active {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  border-color: var(--color-primary-text);
}
.btn-not-interested.active {
  background: var(--color-error-bg);
  color: var(--color-error-text);
  border-color: var(--color-error-text);
}
.btn-feedback:disabled {
  opacity: 0.55;
  cursor: default;
}

.feedback-done {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  height: 24px;
  padding: 0 9px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.feedback-done svg {
  color: var(--color-primary-text);
}

/* RAG 引用 */
.sources-section {
  margin-top: 2px;
}

.sources-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border-radius: var(--radius-full);
  border: 1px solid transparent;
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.sources-toggle:hover {
  border-color: var(--color-primary-text);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

.sources-arrow {
  font-size: var(--text-2xs);
}

.sources-external-count {
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-primary-text);
  font-size: var(--text-2xs);
  line-height: 16px;
}

.sources-list {
  margin-top: var(--space-2);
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
  font-weight: var(--weight-medium);
}

.source-group-head span {
  font-weight: var(--weight-medium);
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
  padding: 10px 12px;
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
  width: 20px;
  height: 20px;
  padding: 0;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-2xs);
  font-weight: var(--weight-semibold);
}
.source-title {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--color-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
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
  font-size: var(--text-xs);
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
  font-size: var(--text-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-icon {
  width: 12px;
  height: 12px;
  border-radius: 2px;
  flex: 0 0 auto;
}
.source-type {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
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
  .chat-bubble.user .bubble-body {
    width: fit-content;
    max-width: 82%;
  }
}
</style>
